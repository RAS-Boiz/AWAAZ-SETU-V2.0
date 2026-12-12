"""POST /complaints: one transaction, idempotent, writes to the outbox.

Contracts v1 adds routing (department + deadline), grouping and priority:
a complaint joins an open ticket of the same category within 150 m (300 m for water),
created in the last 30 days, with a similar meaning (cosine >= 0.6). A transaction-level
advisory lock per (city, category) makes simultaneous identical complaints queue up, so they
can never create two tickets. Complaints without an exact place never group.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.events import (
    EventType,
    ReporterJoined,
    TicketPriorityChanged,
)
from awaaz_contracts.models import (
    OPEN_STATUSES,
    ComplaintCreated,
    CreateComplaint,
    LocationSource,
    Priority,
    TicketEventKind,
    WardSource,
)
from core_api.db.models import (
    CallSession,
    Complaint,
    IdempotencyKey,
    Outbox,
    Ticket,
    TicketReporter,
)
from core_api.db.session import get_session
from core_api.embeddings import embedder
from core_api.events import history, outbox_event
from core_api.modules.auth.deps import Reporter, current_reporter
from core_api.modules.callbacks.api import new_callback
from core_api.modules.citizens.service import upsert_citizen
from core_api.modules.geo.service import CachedLandmark, index
from core_api.modules.routing.rules import route_for
from core_api.modules.wards import LANDMARK_CLEARANCE_M, ward_at
from core_api.settings import settings

log = logging.getLogger(__name__)
router = APIRouter(tags=["complaints"])

IdemKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]


def priority_for(injury: bool, emergency: bool, reporters: int) -> Priority:
    if emergency or (injury and reporters >= 20):
        return Priority.CRITICAL
    if injury or reporters >= 10:
        return Priority.HIGH
    return Priority.NORMAL


def _point(lat: float, lng: float) -> Any:
    # lat/lng are validated floats (contracts), so formatting them into WKT is safe.
    return func.ST_GeogFromText(f"SRID=4326;POINT({lng} {lat})")


async def _stored_response(db: AsyncSession, key: str) -> ComplaintCreated | None:
    async with db.begin():
        hit = await db.get(IdempotencyKey, key)
        return ComplaintCreated.model_validate(hit.response) if hit else None


async def _landmark(db: AsyncSession, landmark_id: int | None) -> CachedLandmark | None:
    if landmark_id is None:
        return None
    for lm in await index.landmarks(db, settings.city_id):
        if lm.id == landmark_id:
            return lm
    raise HTTPException(status_code=422, detail=f"unknown landmark_id {landmark_id}")


async def _nearest_ward(db: AsyncSession, lat: float, lng: float) -> str | None:
    row = await db.execute(
        text(
            "SELECT ward_id FROM landmarks WHERE city_id = :city AND kind = 'landmark' "
            "AND ST_DWithin(location, ST_MakePoint(:lng, :lat)::geography, 2000) "
            "ORDER BY location <-> ST_MakePoint(:lng, :lat)::geography LIMIT 1"
        ),
        {"city": settings.city_id, "lat": lat, "lng": lng},
    )
    return row.scalar_one_or_none()


async def _find_group(
    db: AsyncSession, category: str, lat: float, lng: float, embedding: np.ndarray
) -> Ticket | None:
    radius = settings.group_radius_water_m if category == "water" else settings.group_radius_m
    point = _point(lat, lng)
    query = (
        select(Ticket)
        .where(
            Ticket.city_id == settings.city_id,
            Ticket.category == category,
            Ticket.status.in_([s.value for s in OPEN_STATUSES]),
            Ticket.created_at > func.now() - timedelta(days=settings.group_days),
            Ticket.location.is_not(None),
            Ticket.embedding.is_not(None),
            func.ST_DWithin(Ticket.location, point, radius),
            1 - Ticket.embedding.cosine_distance(embedding) >= settings.group_similarity,
        )
        .order_by(func.ST_Distance(Ticket.location, point))
        .limit(1)
        .with_for_update()
    )
    return (await db.execute(query)).scalar_one_or_none()


@router.post("/complaints", response_model=ComplaintCreated)
async def create_complaint(
    body: CreateComplaint,
    idempotency_key: IdemKey,
    reporter: Reporter = Depends(current_reporter),
    db: AsyncSession = Depends(get_session),
) -> ComplaintCreated:
    caller_phone = body.caller_phone
    if reporter.kind == "citizen" and reporter.phone:
        # A web complaint is filed under the number the citizen verified, whatever the body
        # says, and its retry key is scoped to that number.
        caller_phone = reporter.phone
        idempotency_key = f"citizen:{reporter.phone}:{idempotency_key}"

    if (cached := await _stored_response(db, idempotency_key)) is not None:
        return cached  # retry -> same answer
    if body.location_source == LocationSource.PLACE_SEARCH and reporter.kind != "service":
        raise HTTPException(422, detail="Only the voice agent files map-search locations")

    # Work that needs no lock happens before the transaction.
    async with db.begin():
        landmark = await _landmark(db, body.landmark_id)
    lat, lng = body.lat, body.lng
    if lat is None and landmark is not None:
        lat, lng = landmark.lat, landmark.lng
    precise = (landmark is not None and landmark.kind == "landmark") or body.lat is not None
    needs_review = body.needs_review or not precise
    meaning = body.transcript.strip() or body.summary_en
    category = body.category.value
    embedding = await embedder.embed_meaning(category, meaning) if meaning else None

    try:
        async with db.begin():  # ONE transaction: ticket + complaint + reporter + events + key
            # A point of its own (GPS, pin, map search) is more exact than an area's ward.
            ward = landmark.ward_id if landmark and body.lat is None else None
            if ward is None and lat is not None and lng is not None:
                ward = await _nearest_ward(db, lat, lng)
            # Serialise complaints of one category in the city: identical simultaneous
            # complaints queue here, and the second sees the first one's ticket.
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": f"{settings.city_id}:{category}"},
            )
            ticket = None
            if precise and not body.needs_review and embedding is not None:
                assert lat is not None and lng is not None
                ticket = await _find_group(db, category, lat, lng, embedding)

            now = datetime.now(UTC)
            events: list[Outbox] = []
            if ticket is not None:
                before = Priority(ticket.priority)
                ticket.reporter_count += 1
                if body.injury and not ticket.injury:
                    route = await route_for(db, ticket.city_id, category, ticket.ward_id)
                    sooner = route.deadline(ticket.created_at, injury=True)
                    ticket.deadline_at = min(ticket.deadline_at or sooner, sooner)
                ticket.injury = ticket.injury or body.injury
                ticket.emergency = ticket.emergency or body.emergency
                after = priority_for(ticket.injury, ticket.emergency, ticket.reporter_count)
                ticket.priority = after.value
                is_duplicate = True
            else:
                route = await route_for(db, settings.city_id, category, ward)
                after = priority_for(body.injury, body.emergency, 1)
                before = after
                # A known landmark (not just an area) decides the ward it falls in.
                gba_ward = None
                if landmark is not None and landmark.kind == "landmark" and body.lat is None:
                    gba_ward = await ward_at(db, landmark.lat, landmark.lng, LANDMARK_CLEARANCE_M)
                ticket = Ticket(
                    city_id=settings.city_id,
                    category=category,
                    department=route.department,
                    officer_title=route.officer_title,
                    deadline_at=route.deadline(now, body.injury),
                    priority=after.value,
                    injury=body.injury,
                    emergency=body.emergency,
                    needs_review=needs_review,
                    summary_en=body.summary_en or None,
                    ward_id=ward,
                    ward_corporation=gba_ward[0] if gba_ward else None,
                    ward_number=gba_ward[1] if gba_ward else None,
                    ward_source=WardSource.LANDMARK.value if gba_ward else None,
                    landmark_id=landmark.id if landmark else None,
                    location=_point(lat, lng) if lat is not None and lng is not None else None,
                    embedding=embedding,
                )
                db.add(ticket)
                is_duplicate = False
            await db.flush()  # assigns id and number (eager_defaults)

            if reporter.kind == "service" and caller_phone in ("", "unknown"):
                # Vobiz's stream doesn't carry the caller; the answer URL stored it on the session.
                call = await db.get(CallSession, body.session_id)
                caller_phone = (call.caller_phone if call else None) or caller_phone

            citizen_id = await upsert_citizen(db, caller_phone, body.lang)
            gps = body.lat is not None and body.lng is not None
            complaint = Complaint(
                ticket_id=ticket.id,
                session_id=body.session_id,
                caller_phone=caller_phone,
                transcript=body.transcript,
                lang=body.lang,
                location_text=(body.landmark_text or body.place_text or "").strip() or None,
                location=_point(body.lat, body.lng) if gps else None,  # type: ignore[arg-type]
                location_source=(body.location_source or LocationSource.GPS)
                if gps
                else LocationSource.NONE,
                # Curated coordinates are useful map fallbacks, not GPS-grade precision.
                location_accuracy_m=(
                    body.accuracy_m
                    if gps
                    else 1_500.0
                    if landmark is not None and landmark.kind == "area"
                    else 200.0
                    if landmark is not None
                    else None
                ),
                injury=body.injury,
                emergency=body.emergency,
                summary_en=body.summary_en or None,
                landmark_id=landmark.id if landmark else None,
                embedding=embedding,
                citizen_id=citizen_id,
            )
            db.add(complaint)
            await db.flush()
            db.add(TicketReporter(ticket_id=ticket.id, complaint_id=complaint.id))
            if body.callback_reason is not None and reporter.kind == "service":
                db.add(
                    new_callback(
                        body.session_id,
                        caller_phone if caller_phone not in ("", "unknown") else None,
                        body.callback_reason,
                        body.transcript,
                        ticket.id,
                    )
                )

            number = f"AS-{ticket.number}"
            db.add(
                history(
                    ticket.id,
                    TicketEventKind.REPORTER_JOINED if is_duplicate else TicketEventKind.CREATED,
                    data={
                        "complaint_id": str(complaint.id),
                        "reporter_count": ticket.reporter_count,
                        "lang": body.lang,
                    },
                )
            )
            if after != before:
                db.add(
                    history(
                        ticket.id,
                        TicketEventKind.PRIORITY_CHANGED,
                        data={"from": before.value, "to": after.value},
                    )
                )
            if is_duplicate:
                joined = ReporterJoined(
                    ticket_id=str(ticket.id),
                    complaint_id=str(complaint.id),
                    reporter_count=ticket.reporter_count,
                )
                events.append(
                    outbox_event(EventType.REPORTER_JOINED, str(ticket.id), joined.model_dump())
                )
                if after != before:
                    changed = TicketPriorityChanged(
                        ticket_id=str(ticket.id), from_=before.value, to=after.value
                    )
                    events.append(
                        outbox_event(
                            EventType.TICKET_PRIORITY_CHANGED,
                            str(ticket.id),
                            changed.model_dump(by_alias=True),
                        )
                    )
            else:
                events.append(
                    outbox_event(
                        EventType.TICKET_CREATED,
                        str(ticket.id),
                        {
                            "ticket_id": str(ticket.id),
                            "number": number,
                            "category": category,
                            "priority": after.value,
                            "department": ticket.department,
                        },
                    )
                )
            db.add_all(events)

            resp = ComplaintCreated(
                complaint_id=complaint.id,
                ticket_id=ticket.id,
                ticket_number=number,
                is_duplicate=is_duplicate,
                reporter_count=ticket.reporter_count,
                department=ticket.department or "",
                deadline_at=ticket.deadline_at,
                priority=Priority(ticket.priority),
            )
            # The primary key on idempotency_keys makes concurrent identical requests
            # collide here: exactly one commits, the rest roll back everything.
            db.add(IdempotencyKey(key=idempotency_key, response=resp.model_dump(mode="json")))
        log.info(
            "complaint %s -> %s (duplicate=%s reporters=%d priority=%s review=%s)",
            complaint.id,
            number,
            is_duplicate,
            resp.reporter_count,
            resp.priority.value,
            needs_review,
        )
        return resp
    except IntegrityError:
        pass  # lost the race; the transaction was rolled back

    if (cached := await _stored_response(db, idempotency_key)) is not None:
        return cached
    raise HTTPException(status_code=409, detail="Conflicting request; retry")
