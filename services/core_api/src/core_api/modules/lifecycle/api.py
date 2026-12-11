"""Ticket lifecycle for officers: change the status, upload a resolution photo, read history.

A status change, its history row and its outbox events are written in one transaction.
Photos live on a volume like call recordings, behind HMAC-signed links; S3 can replace the
storage later without changing the API.
"""

import hashlib
import hmac
import re
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.events import (
    EventType,
    TicketReopened,
    TicketResolved,
    TicketStatusChanged,
)
from awaaz_contracts.models import (
    ActorKind,
    NoteCode,
    PhotoUploaded,
    StatusChange,
    TicketEventKind,
    TicketEventView,
    TicketStatus,
    TicketSummary,
    can_transition,
)
from core_api.db.models import Officer, Ticket, TicketEvent
from core_api.db.session import get_session
from core_api.events import history, outbox_event
from core_api.modules.auth.deps import current_officer
from core_api.modules.tickets.api import _summary, _summary_query
from core_api.settings import settings

router = APIRouter(tags=["lifecycle"])

MAX_PHOTO_BYTES = 8 * 1024 * 1024
PHOTO_LINK_SECONDS = 3600
_PHOTO_KEY = re.compile(r"^([0-9a-f-]{36})/([0-9a-f]{32})\.(jpg|png|webp)$")


def _photo_type(head: bytes) -> str | None:
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def photo_path(key: str) -> Path:
    return Path(settings.photos_dir) / key


def _photo_belongs(key: str, ticket_id: uuid.UUID) -> bool:
    m = _PHOTO_KEY.match(key)
    return bool(m) and m.group(1) == str(ticket_id) and photo_path(key).is_file()  # type: ignore[union-attr]


def _sign(key: str, expires: int) -> str:
    msg = f"photo:{key}:{expires}".encode()
    return hmac.new(settings.core_api_service_token.encode(), msg, hashlib.sha256).hexdigest()


def photo_url(key: str) -> str:
    expires = int(time.time()) + PHOTO_LINK_SECONDS
    return (
        f"{settings.public_api_base.rstrip('/')}/photos/{key}"
        f"?expires={expires}&sig={_sign(key, expires)}"
    )


@router.post("/tickets/{ticket_id}/photos", response_model=PhotoUploaded, status_code=201)
async def upload_photo(
    ticket_id: uuid.UUID,
    file: UploadFile,
    _: Officer = Depends(current_officer),
    db: AsyncSession = Depends(get_session),
) -> PhotoUploaded:
    if await db.get(Ticket, ticket_id) is None:
        raise HTTPException(404, detail="ticket not found")
    body = await file.read(MAX_PHOTO_BYTES + 1)
    if len(body) > MAX_PHOTO_BYTES:
        raise HTTPException(413, detail="The photo must be under 8 MB")
    ext = _photo_type(body[:16])
    if ext is None:
        raise HTTPException(422, detail="Upload a JPEG, PNG or WebP photo")
    key = f"{ticket_id}/{uuid.uuid4().hex}.{ext}"
    path = photo_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(body)
    tmp.replace(path)
    return PhotoUploaded(photo_key=key)


@router.get("/photos/{ticket_id}/{name}")
async def photo(ticket_id: str, name: str, expires: int, sig: str) -> FileResponse:
    key = f"{ticket_id}/{name}"
    if not settings.core_api_service_token or expires < time.time():
        raise HTTPException(403, detail="link expired")
    if not _PHOTO_KEY.match(key) or not hmac.compare_digest(sig, _sign(key, expires)):
        raise HTTPException(403, detail="bad signature")
    if not photo_path(key).is_file():
        raise HTTPException(404, detail="no photo")
    return FileResponse(photo_path(key))


def _status(value: str) -> TicketStatus:
    try:
        return TicketStatus(value)
    except ValueError:  # a status written before contracts v2
        return TicketStatus.NEW


@router.patch("/tickets/{ticket_id}/status", response_model=TicketSummary)
async def change_status(
    ticket_id: uuid.UUID,
    body: StatusChange,
    officer: Officer = Depends(current_officer),
    db: AsyncSession = Depends(get_session),
) -> TicketSummary:
    async with db.begin():
        ticket = await db.get(Ticket, ticket_id, with_for_update=True)
        if ticket is None:
            raise HTTPException(404, detail="ticket not found")
        current = _status(ticket.status)
        if not can_transition(current, body.status):
            raise HTTPException(
                409, detail=f"A ticket that is {current.value} cannot become {body.status.value}"
            )
        if body.photo_key is not None and not _photo_belongs(body.photo_key, ticket_id):
            raise HTTPException(422, detail="That photo was not uploaded for this ticket")
        if body.status == TicketStatus.RESOLVED and body.photo_key is None:
            raise HTTPException(422, detail="Add a photo of the fixed problem to resolve it")

        ticket.status = body.status.value
        db.add(
            history(
                ticket.id,
                TicketEventKind.STATUS_CHANGED,
                actor=ActorKind.OFFICER,
                officer_id=officer.id,
                from_status=current.value,
                to_status=body.status.value,
                note_code=body.note_code.value,
                note=(body.note or "").strip() or None,
                photo_key=body.photo_key,
            )
        )
        aggregate = str(ticket.id)
        changed = TicketStatusChanged(
            ticket_id=aggregate,
            from_status=current.value,
            to_status=body.status.value,
            note_code=body.note_code.value,
            actor_kind=ActorKind.OFFICER.value,
            actor_id=str(officer.id),
        )
        events = [outbox_event(EventType.TICKET_STATUS_CHANGED, aggregate, changed.model_dump())]
        if body.status == TicketStatus.RESOLVED:
            resolved = TicketResolved(
                ticket_id=aggregate, photo_key=body.photo_key, reporter_count=ticket.reporter_count
            )
            events.append(outbox_event(EventType.TICKET_RESOLVED, aggregate, resolved.model_dump()))
        elif body.status == TicketStatus.REOPENED:
            reopened = TicketReopened(ticket_id=aggregate, reason=body.note_code.value)
            events.append(outbox_event(EventType.TICKET_REOPENED, aggregate, reopened.model_dump()))
        db.add_all(events)
    row = (await db.execute(_summary_query()[0].where(Ticket.id == ticket_id))).one()
    return TicketSummary(**_summary(row))


@router.get(
    "/tickets/{ticket_id}/events",
    response_model=list[TicketEventView],
    dependencies=[Depends(current_officer)],
)
async def ticket_events(
    ticket_id: uuid.UUID, db: AsyncSession = Depends(get_session)
) -> list[TicketEventView]:
    rows = await db.execute(
        select(TicketEvent, Officer.name)
        .outerjoin(Officer, Officer.id == TicketEvent.actor_officer_id)
        .where(TicketEvent.ticket_id == ticket_id)
        .order_by(TicketEvent.created_at, TicketEvent.id)
    )
    return [
        TicketEventView(
            id=e.id,
            kind=TicketEventKind(e.kind),
            created_at=e.created_at,
            actor_kind=ActorKind(e.actor_kind),
            actor_name=name,
            from_status=_status(e.from_status) if e.from_status else None,
            to_status=_status(e.to_status) if e.to_status else None,
            note_code=NoteCode(e.note_code) if e.note_code else None,
            note=e.note,
            has_photo=e.photo_key is not None,
            photo_url=photo_url(e.photo_key)
            if e.photo_key and photo_path(e.photo_key).is_file()
            else None,
            data=e.data,
        )
        for e, name in rows
    ]
