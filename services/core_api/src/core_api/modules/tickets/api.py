from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import Category, TicketSummary
from core_api.db.models import Ticket
from core_api.db.session import get_session

router = APIRouter(tags=["tickets"])


@router.get("/tickets", response_model=list[TicketSummary])
async def list_tickets(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
) -> list[TicketSummary]:
    rows = (
        await db.execute(select(Ticket).order_by(Ticket.created_at.desc()).limit(limit))
    ).scalars()
    return [
        TicketSummary(
            id=t.id,
            number=f"AS-{t.number}",
            category=Category(t.category),
            status=t.status,
            reporter_count=t.reporter_count,
            created_at=t.created_at.isoformat(),
        )
        for t in rows
    ]
