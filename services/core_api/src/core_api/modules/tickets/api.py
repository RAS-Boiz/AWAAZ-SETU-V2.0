"""Tickets for the officer dashboard: list (map + table), detail, and pin correction."""

from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, exists, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import (
    ActorKind,
    Category,
    LocationSource,
    Priority,
    ReporterView,
    TicketDetail,
    TicketEventKind,
    TicketLocationUpdate,
    TicketSummary,
    WardStatus,
    WardSummary,
)
from core_api.db.models import BengaluruWard, Complaint, Landmark, Ticket
from core_api.db.models import Officer as OfficerRow
from core_api.db.session import get_session
from core_api.events import history
from core_api.modules.auth.deps import current_citizen_phone, current_officer
from core_api.modules.geo.service import add_alias, index
from core_api.settings import settings
from core_api.ward_suggestions import suggest_wards

router = APIRouter(tags=["tickets"])
Officer = [Depends(current_officer)]

_PRIORITY_RANK = case((Ticket.priority == "critical", 0), (Ticket.priority == "high", 1), else_=2)


def mask_phone(phone: str) -> str:
    digits = [c for c in phone if c.isdigit()]
    return "•••• " + "".join(digits[-4:]) if len(digits) >= 4 else "unknown"


def recording_path(session_id: str) -> Path:
    return Path(settings.recordings_dir) / f"{session_id}.wav"


def _summary_query() -> Any:
    ticket_point = func.geometry(Ticket.location)
    complaint_point = func.geometry(Complaint.location)
    first = (
        select(
            Complaint.location_text,
            Complaint.location_source,
            Complaint.location_accuracy_m.label("accuracy_m"),
            complaint_point.label("point"),
            func.ST_Y(complaint_point).label("c_lat"),
            func.ST_X(complaint_point).label("c_lng"),
        )
        .where(Complaint.ticket_id == Ticket.id)
        .order_by(Complaint.created_at, Complaint.id)
        .correlate(Ticket)
        .limit(1)
        .lateral()
    )
    # The ward is identified only from a map pin or a GPS fix with a known accuracy, inside
    # exactly one ward and clear of its edge by the accuracy (at least 15 m). Spoken places
    # and geocoded neighbourhood centres stay "verification needed", with name suggestions.
    ward = (
        select(
            BengaluruWard.corporation,
            BengaluruWard.number,
            BengaluruWard.name,
            BengaluruWard.name_kn,
            BengaluruWard.boundary_version,
            func.count().over().label("matches"),
            func.ST_Distance(
                func.geography(func.ST_Boundary(BengaluruWard.boundary)),
                func.geography(first.c.point),
            ).label("clearance"),
        )
        .where(
            (first.c.location_source == LocationSource.MAP_PIN)
            | ((first.c.location_source == LocationSource.GPS) & first.c.accuracy_m.is_not(None)),
            func.ST_Covers(BengaluruWard.boundary, first.c.point),
        )
        .correlate(first)
        .limit(1)
        .lateral()
    )
    return (
        select(
            Ticket,
            first.c.location_text,
            first.c.location_source,
            first.c.c_lat,
            first.c.c_lng,
            func.ST_Y(ticket_point).label("t_lat"),
            func.ST_X(ticket_point).label("t_lng"),
            Landmark.name.label("landmark_name"),
            ward.c.corporation,
            ward.c.number.label("ward_number"),
            ward.c.name.label("ward_name"),
            ward.c.name_kn.label("ward_name_kn"),
            ward.c.boundary_version,
        )
        .select_from(Ticket)
        .outerjoin(first, true())
        .outerjoin(
            ward,
            (ward.c.matches == 1)
            & (ward.c.clearance > func.greatest(15, func.coalesce(first.c.accuracy_m, 0))),
        )
        .outerjoin(Landmark, Landmark.id == Ticket.landmark_id)
    ), ward


def _summary(row: Any) -> dict[str, Any]:
    t, source = row.Ticket, row.location_source
    if row.t_lat is not None:  # the ticket's own point: landmark, GPS, map pin or officer's pin
        lat, lng = row.t_lat, row.t_lng
        src = LocationSource(source) if source in ("gps", "map_pin") else LocationSource.GEOCODED
    else:  # fall back to the first complaint (e.g. a place name geocoded by the worker)
        lat, lng = row.c_lat, row.c_lng
        src = LocationSource(source or LocationSource.NONE)
    ward = (
        WardSummary(
            corporation=row.corporation,
            number=row.ward_number,
            name=row.ward_name,
            name_kn=row.ward_name_kn,
            boundary_version=row.boundary_version,
        )
        if row.corporation
        else None
    )
    return {
        "id": t.id,
        "number": f"AS-{t.number}",
        "category": Category(t.category),
        "status": t.status,
        "reporter_count": t.reporter_count,
        "created_at": t.created_at.isoformat(),
        "place_text": row.location_text or row.landmark_name,
        "lat": lat,
        "lng": lng,
        "location_source": src if lat is not None else LocationSource.NONE,
        "priority": Priority(t.priority),
        "department": t.department,
        "deadline_at": t.deadline_at.isoformat() if t.deadline_at else None,
        "summary_en": t.summary_en,
        "needs_review": t.needs_review,
        "injury": t.injury,
        "emergency": t.emergency,
        "landmark_name": row.landmark_name,
        "ward_id": t.ward_id,
        "ward_status": WardStatus.IDENTIFIED if ward else WardStatus.VERIFICATION_NEEDED,
        "ward": ward,
        "suggested_wards": [] if ward else suggest_wards(row.location_text),
    }


@router.get("/tickets", response_model=list[TicketSummary], dependencies=Officer)
async def list_tickets(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
    ticket_id: UUID | None = None,
    sort: Literal["newest", "priority", "reporters"] = "newest",
    needs_review: bool | None = None,
    corporation: str | None = None,
    ward_number: int | None = Query(None, ge=1),
    ward_status: WardStatus | None = None,
) -> list[TicketSummary]:
    if ward_number is not None and not corporation:
        raise HTTPException(422, "A ward number requires its corporation")
    query, ward = _summary_query()
    if ticket_id is not None:
        query = query.where(Ticket.id == ticket_id)
    if needs_review is not None:
        query = query.where(Ticket.needs_review.is_(needs_review))
    if corporation:
        query = query.where(ward.c.corporation == corporation)
    if ward_number is not None:
        query = query.where(ward.c.number == ward_number)
    if ward_status == WardStatus.VERIFICATION_NEEDED:
        query = query.where(ward.c.corporation.is_(None))
    elif ward_status == WardStatus.IDENTIFIED:
        query = query.where(ward.c.corporation.is_not(None))
    order = {
        "newest": (Ticket.created_at.desc(),),
        "priority": (_PRIORITY_RANK, Ticket.reporter_count.desc(), Ticket.created_at.desc()),
        "reporters": (Ticket.reporter_count.desc(), _PRIORITY_RANK, Ticket.created_at.desc()),
    }[sort]
    rows = await db.execute(query.order_by(*order).limit(limit))
    return [TicketSummary(**_summary(row)) for row in rows]


@router.get("/tickets/{ticket_id}", response_model=TicketDetail, dependencies=Officer)
async def ticket_detail(ticket_id: UUID, db: AsyncSession = Depends(get_session)) -> TicketDetail:
    row = (await db.execute(_summary_query()[0].where(Ticket.id == ticket_id))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="ticket not found")
    complaints = (
        await db.execute(
            select(Complaint)
            .where(Complaint.ticket_id == ticket_id)
            .order_by(Complaint.created_at, Complaint.id)
        )
    ).scalars()
    reporters = [
        ReporterView(
            complaint_id=c.id,
            created_at=c.created_at.isoformat(),
            lang=c.lang,
            transcript=c.transcript,
            summary_en=c.summary_en,
            landmark_text=c.location_text,
            caller=mask_phone(c.caller_phone),
            injury=c.injury,
            has_recording=recording_path(c.session_id).is_file(),
        )
        for c in complaints
    ]
    return TicketDetail(**_summary(row), reporters=reporters)


@router.patch("/tickets/{ticket_id}/location", response_model=TicketSummary)
async def set_location(
    ticket_id: UUID,
    body: TicketLocationUpdate,
    officer: OfficerRow = Depends(current_officer),
    db: AsyncSession = Depends(get_session),
) -> TicketSummary:
    async with db.begin():
        ticket = await db.get(Ticket, ticket_id, with_for_update=True)
        if ticket is None:
            raise HTTPException(status_code=404, detail="ticket not found")
        if body.landmark_id is not None:
            landmarks = {lm.id: lm for lm in await index.landmarks(db, ticket.city_id)}
            lm = landmarks.get(body.landmark_id)
            if lm is None:
                raise HTTPException(status_code=422, detail="unknown landmark")
            lat, lng = lm.lat, lm.lng
            ticket.landmark_id, ticket.ward_id = lm.id, lm.ward_id
            # Learning: the caller's words for this place become a new alias.
            phrase = (
                await db.execute(
                    select(Complaint.location_text)
                    .where(Complaint.ticket_id == ticket_id, Complaint.location_text.is_not(None))
                    .order_by(Complaint.created_at)
                    .limit(1)
                )
            ).scalar_one_or_none()
            if phrase:
                await add_alias(db, lm.id, phrase)
        else:
            assert body.lat is not None and body.lng is not None
            lat, lng = body.lat, body.lng
        ticket.location = func.ST_GeogFromText(f"SRID=4326;POINT({lng} {lat})")
        ticket.needs_review = False
        db.add(
            history(
                ticket.id,
                TicketEventKind.LOCATION_SET,
                actor=ActorKind.OFFICER,
                officer_id=officer.id,
                data={"landmark_id": body.landmark_id, "lat": lat, "lng": lng},
            )
        )
    row = (await db.execute(_summary_query()[0].where(Ticket.id == ticket_id))).one()
    return TicketSummary(**_summary(row))


@router.get("/citizen/tickets/{ticket_id}", response_model=TicketSummary)
async def citizen_ticket(
    ticket_id: UUID,
    phone: str = Depends(current_citizen_phone),
    db: AsyncSession = Depends(get_session),
) -> TicketSummary:
    """One ticket, for the verified citizen who reported it."""
    reported = exists().where(Complaint.ticket_id == Ticket.id, Complaint.caller_phone == phone)
    row = (await db.execute(_summary_query()[0].where(Ticket.id == ticket_id, reported))).first()
    if row is None:
        raise HTTPException(404, detail="Ticket not found")
    return TicketSummary(**_summary(row))
