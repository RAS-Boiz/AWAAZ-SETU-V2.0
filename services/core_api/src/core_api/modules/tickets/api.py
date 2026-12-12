"""Tickets for the officer dashboard: list (map + table), detail, pin and ward correction.

Ward officers see only the tickets in their own wards; supervisors and admins see them all.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import ColumnElement, case, exists, func, literal, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from awaaz_contracts.models import (
    ActorKind,
    Category,
    LocationSource,
    OfficerRole,
    Priority,
    ReporterView,
    TicketDetail,
    TicketEventKind,
    TicketLocationUpdate,
    TicketSummary,
    TicketWardUpdate,
    WardSource,
    WardStatus,
    WardSummary,
)
from core_api.db.models import (
    BengaluruWard,
    Complaint,
    Landmark,
    OfficerWard,
    Ticket,
    TicketEvent,
)
from core_api.db.models import Officer as OfficerRow
from core_api.db.session import get_session
from core_api.events import history
from core_api.modules.auth.deps import current_citizen_phone, ticket_officer, ward_supervisor
from core_api.modules.geo.service import add_alias, index
from core_api.modules.tickets import export
from core_api.modules.wards import ward_at
from core_api.settings import settings
from core_api.ward_suggestions import suggest_wards

router = APIRouter(tags=["tickets"])

# A spot found by map search during the call is trusted for the ward only when this exact.
PLACE_SEARCH_MAX_ACCURACY_M = 300

_PRIORITY_RANK = case((Ticket.priority == "critical", 0), (Ticket.priority == "high", 1), else_=2)


def mask_phone(phone: str) -> str:
    digits = [c for c in phone if c.isdigit()]
    return "•••• " + "".join(digits[-4:]) if len(digits) >= 4 else "unknown"


def recording_path(session_id: str) -> Path:
    return Path(settings.recordings_dir) / f"{session_id}.wav"


class WardColumns(NamedTuple):
    """The ticket's ward as query columns: the assigned one, else the automatic one."""

    corporation: ColumnElement[Any]
    number: ColumnElement[Any]


def _summary_query() -> tuple[Any, WardColumns]:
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
    # The ward is identified only from a map pin, a GPS fix with a known accuracy or a spot the
    # agent found by map search during the call, inside exactly one ward and clear of its edge
    # by the accuracy (at least 15 m). Spoken places and geocoded neighbourhood centres stay
    # "verification needed", with name suggestions.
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
            | ((first.c.location_source == LocationSource.GPS) & first.c.accuracy_m.is_not(None))
            | (
                (first.c.location_source == LocationSource.PLACE_SEARCH)
                & (first.c.accuracy_m <= PLACE_SEARCH_MAX_ACCURACY_M)
            ),
            func.ST_Covers(BengaluruWard.boundary, first.c.point),
        )
        .correlate(first)
        .limit(1)
        .lateral()
    )
    # A ward set on the ticket (from a landmark or by an officer) wins over the automatic one.
    assigned = aliased(BengaluruWard, name="assigned")
    corporation = func.coalesce(assigned.corporation, ward.c.corporation)
    number = func.coalesce(assigned.number, ward.c.number)
    source = case(
        (assigned.corporation.is_not(None), Ticket.ward_source),
        (ward.c.corporation.is_not(None), literal(WardSource.AUTO.value)),
        else_=None,
    )
    return (
        select(
            Ticket,
            first.c.location_text,
            first.c.location_source,
            first.c.accuracy_m,
            first.c.c_lat,
            first.c.c_lng,
            func.ST_Y(ticket_point).label("t_lat"),
            func.ST_X(ticket_point).label("t_lng"),
            Landmark.name.label("landmark_name"),
            corporation.label("corporation"),
            number.label("ward_number"),
            func.coalesce(assigned.name, ward.c.name).label("ward_name"),
            func.coalesce(assigned.name_kn, ward.c.name_kn).label("ward_name_kn"),
            func.coalesce(assigned.boundary_version, ward.c.boundary_version).label(
                "boundary_version"
            ),
            source.label("ward_source"),
        )
        .select_from(Ticket)
        .outerjoin(first, true())
        .outerjoin(
            ward,
            (ward.c.matches == 1)
            & (ward.c.clearance > func.greatest(15, func.coalesce(first.c.accuracy_m, 0))),
        )
        .outerjoin(
            assigned,
            (assigned.corporation == Ticket.ward_corporation)
            & (assigned.number == Ticket.ward_number),
        )
        .outerjoin(Landmark, Landmark.id == Ticket.landmark_id)
    ), WardColumns(corporation, number)


def _visible_to(officer: OfficerRow, ward: WardColumns) -> ColumnElement[bool]:
    """Ward officers see the tickets in their wards; everyone else who works tickets sees all."""
    if officer.role != OfficerRole.WARD_OFFICER:
        return true()
    return exists().where(
        OfficerWard.officer_id == officer.id,
        OfficerWard.corporation == ward.corporation,
        OfficerWard.number == ward.number,
    )


def visible_tickets(officer: OfficerRow) -> Any:
    query, ward = _summary_query()
    return query.where(_visible_to(officer, ward))


async def visible_ticket(db: AsyncSession, officer: OfficerRow, ticket_id: UUID) -> Any:
    """The ticket's summary row, or 404 when it does not exist or is outside the officer's wards."""
    row = (await db.execute(visible_tickets(officer).where(Ticket.id == ticket_id))).first()
    if row is None:
        raise HTTPException(status_code=404, detail="ticket not found")
    return row


def _summary(row: Any) -> dict[str, Any]:
    t, source = row.Ticket, row.location_source
    if row.t_lat is not None:  # the ticket's own point: landmark, GPS, map pin or officer's pin
        lat, lng = row.t_lat, row.t_lng
        exact = ("gps", "map_pin", "place_search")
        src = LocationSource(source) if source in exact else LocationSource.GEOCODED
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
        "location_accuracy_m": row.accuracy_m,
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
        "ward_source": WardSource(row.ward_source) if ward and row.ward_source else None,
        "suggested_wards": [] if ward else suggest_wards(row.location_text),
    }


class TicketFilters(NamedTuple):
    """The dashboard's filters, shared by the list and the Excel export."""

    sort: Literal["newest", "priority", "reporters"]
    needs_review: bool | None
    corporation: str | None
    ward_number: int | None
    ward_status: WardStatus | None


def ticket_filters(
    sort: Literal["newest", "priority", "reporters"] = "newest",
    needs_review: bool | None = None,
    corporation: str | None = None,
    ward_number: int | None = Query(None, ge=1),
    ward_status: WardStatus | None = None,
) -> TicketFilters:
    if ward_number is not None and not corporation:
        raise HTTPException(422, "A ward number requires its corporation")
    return TicketFilters(sort, needs_review, corporation, ward_number, ward_status)


def _filtered(officer: OfficerRow, f: TicketFilters) -> Any:
    query, ward = _summary_query()
    query = query.where(_visible_to(officer, ward))
    if f.needs_review is not None:
        query = query.where(Ticket.needs_review.is_(f.needs_review))
    if f.corporation:
        query = query.where(ward.corporation == f.corporation)
    if f.ward_number is not None:
        query = query.where(ward.number == f.ward_number)
    if f.ward_status == WardStatus.VERIFICATION_NEEDED:
        query = query.where(ward.corporation.is_(None))
    elif f.ward_status == WardStatus.IDENTIFIED:
        query = query.where(ward.corporation.is_not(None))
    order = {
        "newest": (Ticket.created_at.desc(),),
        "priority": (_PRIORITY_RANK, Ticket.reporter_count.desc(), Ticket.created_at.desc()),
        "reporters": (Ticket.reporter_count.desc(), _PRIORITY_RANK, Ticket.created_at.desc()),
    }[f.sort]
    return query.order_by(*order)


@router.get("/tickets", response_model=list[TicketSummary])
async def list_tickets(
    officer: OfficerRow = Depends(ticket_officer),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
    ticket_id: UUID | None = None,
    filters: TicketFilters = Depends(ticket_filters),
) -> list[TicketSummary]:
    query = _filtered(officer, filters)
    if ticket_id is not None:
        query = query.where(Ticket.id == ticket_id)
    rows = await db.execute(query.limit(limit))
    return [TicketSummary(**_summary(row)) for row in rows]


EXPORT_MAX = 10_000
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/tickets/export", response_class=Response)
async def export_tickets(
    officer: OfficerRow = Depends(ticket_officer),
    db: AsyncSession = Depends(get_session),
    filters: TicketFilters = Depends(ticket_filters),
) -> Response:
    """The tickets this officer can see, with the dashboard's filters, as an Excel file."""
    rows = (await db.execute(_filtered(officer, filters).limit(EXPORT_MAX))).all()
    tickets = [_summary(row) for row in rows]
    ids = [t["id"] for t in tickets]
    resolved: dict[UUID, datetime] = {}
    reports: list[dict[str, Any]] = []
    if ids:
        # When each ticket was last marked resolved (for "days to resolve").
        resolved = {
            r.ticket_id: r.at
            for r in await db.execute(
                select(TicketEvent.ticket_id, func.max(TicketEvent.created_at).label("at"))
                .where(
                    TicketEvent.ticket_id.in_(ids),
                    TicketEvent.kind == TicketEventKind.STATUS_CHANGED.value,
                    TicketEvent.to_status == "resolved",
                )
                .group_by(TicketEvent.ticket_id)
            )
        }
        numbers = {t["id"]: t["number"] for t in tickets}
        complaints = (
            await db.execute(
                select(Complaint)
                .where(Complaint.ticket_id.in_(ids))
                .order_by(Complaint.created_at, Complaint.id)
            )
        ).scalars()
        reports = [
            {
                "ticket_number": numbers[c.ticket_id],
                "created_at": c.created_at,
                "lang": c.lang,
                "caller": mask_phone(c.caller_phone),
                "injury": c.injury,
                "emergency": c.emergency,
                "place_text": c.location_text,
                "transcript": c.transcript,
                "summary_en": c.summary_en,
            }
            for c in complaints
        ]
    for t in tickets:
        t["resolved_at"] = resolved.get(t["id"])
    now = datetime.now(UTC)
    content = export.workbook(tickets, reports, now)
    name = f"awaaz-tickets-{now.astimezone(export.IST):%Y-%m-%d-%H%M}.xlsx"
    return Response(
        content,
        media_type=XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/tickets/{ticket_id}", response_model=TicketDetail)
async def ticket_detail(
    ticket_id: UUID,
    officer: OfficerRow = Depends(ticket_officer),
    db: AsyncSession = Depends(get_session),
) -> TicketDetail:
    row = await visible_ticket(db, officer, ticket_id)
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
    officer: OfficerRow = Depends(ticket_officer),
    db: AsyncSession = Depends(get_session),
) -> TicketSummary:
    async with db.begin():
        await visible_ticket(db, officer, ticket_id)
        ticket = await db.get(Ticket, ticket_id, with_for_update=True)
        assert ticket is not None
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
        # The officer placed it, so the ward containing that place is the ticket's ward.
        found = await ward_at(db, lat, lng)
        _set_ward(ticket, found, WardSource.OFFICER)
        db.add(
            history(
                ticket.id,
                TicketEventKind.LOCATION_SET,
                actor=ActorKind.OFFICER,
                officer_id=officer.id,
                data={
                    "landmark_id": body.landmark_id,
                    "lat": lat,
                    "lng": lng,
                    "ward": _ward_data(found),
                },
            )
        )
    row = (await db.execute(_summary_query()[0].where(Ticket.id == ticket_id))).one()
    return TicketSummary(**_summary(row))


def _set_ward(ticket: Ticket, ward: tuple[str, int] | None, source: WardSource) -> None:
    ticket.ward_corporation, ticket.ward_number = ward if ward else (None, None)
    ticket.ward_source = source.value if ward else None


def _ward_data(ward: tuple[str, int] | None) -> dict[str, Any] | None:
    return {"corporation": ward[0], "number": ward[1]} if ward else None


@router.patch("/tickets/{ticket_id}/ward", response_model=TicketSummary)
async def set_ward(
    ticket_id: UUID,
    body: TicketWardUpdate,
    officer: OfficerRow = Depends(ward_supervisor),
    db: AsyncSession = Depends(get_session),
) -> TicketSummary:
    """A supervisor assigns the ticket to a ward: its officers then see it."""
    async with db.begin():
        ticket = await db.get(Ticket, ticket_id, with_for_update=True)
        if ticket is None:
            raise HTTPException(status_code=404, detail="ticket not found")
        name = await db.scalar(
            select(BengaluruWard.name).where(
                BengaluruWard.corporation == body.corporation,
                BengaluruWard.number == body.number,
            )
        )
        if name is None:
            raise HTTPException(422, detail=f"There is no ward {body.number} in {body.corporation}")
        before = None
        if ticket.ward_corporation is not None and ticket.ward_number is not None:
            before = (ticket.ward_corporation, ticket.ward_number)
        after = (body.corporation, body.number)
        _set_ward(ticket, after, WardSource.OFFICER)
        db.add(
            history(
                ticket.id,
                TicketEventKind.WARD_SET,
                actor=ActorKind.OFFICER,
                officer_id=officer.id,
                data={
                    "from": _ward_data(before),
                    "to": {"corporation": body.corporation, "number": body.number, "name": name},
                },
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
