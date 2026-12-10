from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import Category, LocationSource, TicketSummary
from core_api.db.models import Complaint, Ticket
from core_api.db.session import get_session

router = APIRouter(tags=["tickets"])


@router.get("/tickets", response_model=list[TicketSummary])
async def list_tickets(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
    ticket_id: UUID | None = None,
) -> list[TicketSummary]:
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
    query = select(Ticket, location).outerjoin(location, true())
    if ticket_id is not None:
        query = query.where(Ticket.id == ticket_id)
    rows = await db.execute(query.order_by(Ticket.created_at.desc()).limit(limit))
    return [
        TicketSummary(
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
        for t, place_text, source, lat, lng in rows
    ]
