from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, exists, func, select, true
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import Category, LocationSource, TicketSummary
from core_api.db.models import Complaint, Ticket
from core_api.db.session import get_session
from core_api.modules.auth.deps import current_citizen_phone, current_officer

router = APIRouter(tags=["tickets"])


def _tickets_with_location() -> Select[Ticket, str | None, str | None, float, float]:
    point = func.geometry(Complaint.location)
    location = (
        select(
            Complaint.location_text,
            Complaint.location_source,
            func.ST_Y(point).label("lat"),
            func.ST_X(point).label("lng"),
        )
        .where(Complaint.ticket_id == Ticket.id)
        .order_by(Complaint.created_at, Complaint.id)
        .limit(1)
        .lateral()
    )
    return select(Ticket, location).outerjoin(location, true())


def _summary(row: Row[Ticket, str | None, str | None, float, float]) -> TicketSummary:
    t, place_text, source, lat, lng = row
    return TicketSummary(
        id=t.id,
        number=f"AS-{t.number}",
        category=Category(t.category),
        status=t.status,
        reporter_count=t.reporter_count,
        created_at=t.created_at.isoformat(),
        place_text=place_text,
        lat=lat,
        lng=lng,
        location_source=LocationSource(source or LocationSource.NONE),
    )


@router.get("/tickets", response_model=list[TicketSummary], dependencies=[Depends(current_officer)])
async def list_tickets(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
    ticket_id: UUID | None = None,
) -> list[TicketSummary]:
    """All tickets, newest first. Officers only."""
    query = _tickets_with_location()
    if ticket_id is not None:
        query = query.where(Ticket.id == ticket_id)
    rows = await db.execute(query.order_by(Ticket.created_at.desc()).limit(limit))
    return [_summary(row) for row in rows]


@router.get("/citizen/tickets/{ticket_id}", response_model=TicketSummary)
async def citizen_ticket(
    ticket_id: UUID,
    phone: str = Depends(current_citizen_phone),
    db: AsyncSession = Depends(get_session),
) -> TicketSummary:
    """One ticket, for the verified citizen who reported it."""
    reported = exists().where(Complaint.ticket_id == Ticket.id, Complaint.caller_phone == phone)
    query = _tickets_with_location().where(Ticket.id == ticket_id, reported)
    row = (await db.execute(query)).first()
    if row is None:
        raise HTTPException(404, detail="Ticket not found")
    return _summary(row)
