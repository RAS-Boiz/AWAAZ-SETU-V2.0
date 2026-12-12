"""Callbacks: the voice agent's human fallback ("our staff will call you within 30 minutes").

The agent logs one when it can't finish a call: together with a needs-review complaint
(POST /complaints with callback_reason) or alone (POST /callbacks) when nothing usable was
said. Officers work the list on the dashboard, oldest first, and mark each one done.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import Select, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import (
    CallbackItem,
    CallbackReason,
    CallbackStatus,
    CallbackUpdate,
    CreateCallback,
)
from core_api.db.models import Callback, CallSession, Officer, Ticket
from core_api.db.session import get_session
from core_api.modules.auth.deps import callback_officer, is_service_token

router = APIRouter(tags=["callbacks"])
CALLBACK_WITHIN = timedelta(minutes=30)  # what the caller is promised


def _service_only(authorization: Annotated[str, Header()] = "") -> None:
    if not is_service_token(authorization):
        raise HTTPException(status_code=401, detail="Service token required")


async def caller_for(db: AsyncSession, session_id: str, given: str | None) -> str | None:
    """Vobiz's stream doesn't carry the caller: the answer URL stored it on the session."""
    if given and given != "unknown":
        return given
    call = await db.get(CallSession, session_id)
    return call.caller_phone if call and call.caller_phone else None


def new_callback(
    session_id: str,
    phone: str | None,
    reason: CallbackReason,
    transcript: str,
    ticket_id: uuid.UUID | None = None,
) -> Callback:
    return Callback(
        session_id=session_id,
        caller_phone=phone,
        reason=reason.value,
        transcript=transcript or None,
        ticket_id=ticket_id,
    )


def _item(cb: Callback, ticket_number: int | None, officer: str | None) -> CallbackItem:
    return CallbackItem(
        id=cb.id,
        session_id=cb.session_id,
        caller_phone=cb.caller_phone,
        reason=CallbackReason(cb.reason),
        transcript=cb.transcript,
        status=CallbackStatus(cb.status),
        created_at=cb.created_at,
        due_at=cb.created_at + CALLBACK_WITHIN,
        ticket_id=cb.ticket_id,
        ticket_number=f"AS-{ticket_number}" if ticket_number is not None else None,
        done_at=cb.done_at,
        done_by=officer,
        note=cb.note,
    )


def _query() -> Select[Callback, int, str]:
    return (
        select(Callback, Ticket.number, Officer.name)
        .outerjoin(Ticket, Ticket.id == Callback.ticket_id)
        .outerjoin(Officer, Officer.id == Callback.done_by)
    )


@router.post("/callbacks", status_code=201, dependencies=[Depends(_service_only)])
async def create_callback(body: CreateCallback, db: AsyncSession = Depends(get_session)) -> None:
    """Idempotent per call: a retry (or a second request for the same call) is a no-op."""
    async with db.begin():
        phone = await caller_for(db, body.session_id, body.caller_phone)
        await db.execute(
            insert(Callback)
            .values(
                id=uuid.uuid4(),
                session_id=body.session_id,
                caller_phone=phone,
                reason=body.reason.value,
                transcript=body.transcript or None,
            )
            .on_conflict_do_nothing(index_elements=[Callback.session_id])
        )


@router.get(
    "/callbacks", response_model=list[CallbackItem], dependencies=[Depends(callback_officer)]
)
async def list_callbacks(
    status: CallbackStatus | None = CallbackStatus.PENDING,
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_session),
) -> list[CallbackItem]:
    """Pending: oldest first (the most overdue on top). Done: most recent first."""
    query = _query()
    if status is not None:
        query = query.where(Callback.status == status.value)
    order = (
        Callback.created_at.asc()
        if status == CallbackStatus.PENDING
        else Callback.created_at.desc()
    )
    rows = (await db.execute(query.order_by(order).limit(limit))).all()
    return [_item(cb, number, name) for cb, number, name in rows]


@router.patch("/callbacks/{callback_id}", response_model=CallbackItem)
async def update_callback(
    callback_id: uuid.UUID,
    body: CallbackUpdate,
    officer: Officer = Depends(callback_officer),
    db: AsyncSession = Depends(get_session),
) -> CallbackItem:
    async with db.begin():
        cb = await db.get(Callback, callback_id, with_for_update=True)
        if cb is None:
            raise HTTPException(status_code=404, detail="callback not found")
        cb.status = body.status.value
        if body.note is not None:
            cb.note = body.note.strip() or None
        done = body.status == CallbackStatus.DONE
        cb.done_at = datetime.now(UTC) if done else None
        cb.done_by = officer.id if done else None
    row = (await db.execute(_query().where(Callback.id == callback_id))).one()
    return _item(*row)
