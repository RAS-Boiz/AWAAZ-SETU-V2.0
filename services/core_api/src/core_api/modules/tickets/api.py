from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import Category, LocationSource, TicketSummary, WardStatus, WardSummary
from core_api.db.models import BengaluruWard, Complaint, Ticket
from core_api.db.session import get_session
from core_api.ward_suggestions import suggest_wards

router = APIRouter(tags=["tickets"])


@router.get("/tickets", response_model=list[TicketSummary])
async def list_tickets(
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
    ticket_id: UUID | None = None,
    corporation: str | None = None,
    ward_number: int | None = Query(None, ge=1),
    ward_status: WardStatus | None = None,
) -> list[TicketSummary]:
    if ward_number is not None and not corporation:
        raise HTTPException(422, "A ward number requires its corporation")
    point = func.geometry(Complaint.location)
    location = (
        select(
            Complaint.location_text,
            Complaint.location_source,
            Complaint.location_accuracy_m.label("accuracy_m"),
            point.label("point"),
            func.ST_Y(point).label("lat"),
            func.ST_X(point).label("lng"),
        )
        .where(Complaint.ticket_id == Ticket.id)
        .order_by(Complaint.created_at, Complaint.id)
        .correlate(Ticket)
        .limit(1)
        .lateral()
    )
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
                func.geography(location.c.point),
            ).label("clearance"),
        )
        .where(
            (location.c.location_source == LocationSource.MAP_PIN)
            | (
                (location.c.location_source == LocationSource.GPS)
                & location.c.accuracy_m.is_not(None)
            ),
            func.ST_Covers(BengaluruWard.boundary, location.c.point),
        )
        .correlate(location)
        .limit(1)
        .lateral()
    )
    query = select(
        Ticket,
        location.c.location_text,
        location.c.location_source,
        location.c.lat,
        location.c.lng,
        ward.c.corporation,
        ward.c.number.label("ward_number"),
        ward.c.name.label("ward_name"),
        ward.c.name_kn.label("ward_name_kn"),
        ward.c.boundary_version,
    ).select_from(
        Ticket.__table__.outerjoin(location, true()).outerjoin(
            ward,
            (ward.c.matches == 1)
            & (ward.c.clearance > func.greatest(15, func.coalesce(location.c.accuracy_m, 0))),
        )
    )
    if ticket_id is not None:
        query = query.where(Ticket.id == ticket_id)
    if corporation:
        query = query.where(ward.c.corporation == corporation)
    if ward_number is not None:
        query = query.where(ward.c.number == ward_number)
    if ward_status == WardStatus.VERIFICATION_NEEDED:
        query = query.where(ward.c.corporation.is_(None))
    if ward_status == WardStatus.IDENTIFIED:
        query = query.where(ward.c.corporation.is_not(None))
    rows = await db.execute(query.order_by(Ticket.created_at.desc()).limit(limit))
    return [
        TicketSummary(
            id=row.Ticket.id,
            number=f"AS-{row.Ticket.number}",
            category=Category(row.Ticket.category),
            status=row.Ticket.status,
            reporter_count=row.Ticket.reporter_count,
            created_at=row.Ticket.created_at.isoformat(),
            place_text=row.location_text,
            lat=row.lat,
            lng=row.lng,
            location_source=LocationSource(row.location_source or LocationSource.NONE),
            ward_status=(
                WardStatus.IDENTIFIED if row.corporation else WardStatus.VERIFICATION_NEEDED
            ),
            ward=(
                WardSummary(
                    corporation=row.corporation,
                    number=row.ward_number,
                    name=row.ward_name,
                    name_kn=row.ward_name_kn,
                    boundary_version=row.boundary_version,
                )
                if row.corporation
                else None
            ),
            suggested_wards=[] if row.corporation else suggest_wards(row.location_text),
        )
        for row in rows
    ]
