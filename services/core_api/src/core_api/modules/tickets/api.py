"""Tickets for the officer dashboard: list (map + table), detail, and pin correction."""

from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case, exists, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import (
    Category,
    LocationSource,
    Priority,
    ReporterView,
    TicketDetail,
    TicketLocationUpdate,
    TicketSummary,
)
from core_api.db.models import Complaint, Landmark, Ticket
from core_api.db.session import get_session
from core_api.modules.auth.deps import current_citizen_phone, current_officer
from core_api.modules.geo.service import add_alias, index
from core_api.settings import settings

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
    first = (
        select(
            Complaint.location_text,
            Complaint.location_source,
            func.ST_Y(func.geometry(Complaint.location)).label("c_lat"),
            func.ST_X(func.geometry(Complaint.location)).label("c_lng"),
        )
        .where(Complaint.ticket_id == Ticket.id)
        .order_by(Complaint.created_at, Complaint.id)
        .limit(1)
        .lateral()
    )
    return (
        select(
            Ticket,
            first,
            func.ST_Y(ticket_point).label("t_lat"),
            func.ST_X(ticket_point).label("t_lng"),
            Landmark.name,
        )
        .select_from(Ticket)
        .outerjoin(first, true())
        .outerjoin(Landmark, Landmark.id == Ticket.landmark_id)
    )


def _summary(row: Any) -> dict[str, Any]:
    t, place_text, source, c_lat, c_lng, t_lat, t_lng, landmark_name = row
    if t_lat is not None:  # the ticket's own point: landmark, GPS or an officer's pin
        lat, lng = t_lat, t_lng
        src = LocationSource(source) if source == "gps" else LocationSource.GEOCODED
    else:  # fall back to the first complaint (e.g. a place name geocoded by the worker)
        lat, lng = c_lat, c_lng
        src = LocationSource(source or LocationSource.NONE)
    return {
        "id": t.id,
        "number": f"AS-{t.number}",
        "category": Category(t.category),
        "status": t.status,
        "reporter_count": t.reporter_count,
        "created_at": t.created_at.isoformat(),
        "place_text": place_text or landmark_name,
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
        "landmark_name": landmark_name,
        "ward_id": t.ward_id,
    }


@router.get("/tickets", response_model=list[TicketSummary], dependencies=Officer)
async def list_tickets(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
    ticket_id: UUID | None = None,
    sort: Literal["newest", "priority", "reporters"] = "newest",
    needs_review: bool | None = None,
) -> list[TicketSummary]:
    query = _summary_query()
    if ticket_id is not None:
        query = query.where(Ticket.id == ticket_id)
    if needs_review is not None:
        query = query.where(Ticket.needs_review.is_(needs_review))
    order = {
        "newest": (Ticket.created_at.desc(),),
        "priority": (_PRIORITY_RANK, Ticket.reporter_count.desc(), Ticket.created_at.desc()),
        "reporters": (Ticket.reporter_count.desc(), _PRIORITY_RANK, Ticket.created_at.desc()),
    }[sort]
    rows = await db.execute(query.order_by(*order).limit(limit))
    return [TicketSummary(**_summary(row)) for row in rows]


@router.get("/tickets/{ticket_id}", response_model=TicketDetail, dependencies=Officer)
async def ticket_detail(ticket_id: UUID, db: AsyncSession = Depends(get_session)) -> TicketDetail:
    row = (await db.execute(_summary_query().where(Ticket.id == ticket_id))).first()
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


@router.patch("/tickets/{ticket_id}/location", response_model=TicketSummary, dependencies=Officer)
async def set_location(
    ticket_id: UUID, body: TicketLocationUpdate, db: AsyncSession = Depends(get_session)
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
    row = (await db.execute(_summary_query().where(Ticket.id == ticket_id))).one()
    return TicketSummary(**_summary(row))


@router.get("/citizen/tickets/{ticket_id}", response_model=TicketSummary)
async def citizen_ticket(
    ticket_id: UUID,
    phone: str = Depends(current_citizen_phone),
    db: AsyncSession = Depends(get_session),
) -> TicketSummary:
    """One ticket, for the verified citizen who reported it."""
    reported = exists().where(Complaint.ticket_id == Ticket.id, Complaint.caller_phone == phone)
    row = (await db.execute(_summary_query().where(Ticket.id == ticket_id, reported))).first()
    if row is None:
        raise HTTPException(404, detail="Ticket not found")
    return TicketSummary(**_summary(row))
