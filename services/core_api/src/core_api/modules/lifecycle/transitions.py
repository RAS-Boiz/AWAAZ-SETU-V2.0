"""One status change: the ticket, its history row and its outbox events, in the caller's
transaction. Officers (PATCH /tickets/{id}/status) and citizens' verify answers both use it."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.events import (
    EventType,
    TicketReopened,
    TicketResolved,
    TicketStatusChanged,
)
from awaaz_contracts.models import ActorKind, NoteCode, TicketEventKind, TicketStatus
from core_api.db.models import Ticket
from core_api.events import history, outbox_event
from core_api.modules.notifications.queue import queue_verify_calls


def current_status(ticket: Ticket) -> TicketStatus:
    try:
        return TicketStatus(ticket.status)
    except ValueError:  # a status written before contracts v2
        return TicketStatus.NEW


async def transition(
    db: AsyncSession,
    ticket: Ticket,
    to: TicketStatus,
    note_code: NoteCode,
    *,
    actor: ActorKind,
    officer_id: uuid.UUID | None = None,
    note: str | None = None,
    photo_key: str | None = None,
    data: dict[str, object] | None = None,
) -> None:
    """Callers check the transition is allowed (can_transition) before calling this."""
    before = current_status(ticket)
    ticket.status = to.value
    db.add(
        history(
            ticket.id,
            TicketEventKind.STATUS_CHANGED,
            actor=actor,
            officer_id=officer_id,
            from_status=before.value,
            to_status=to.value,
            note_code=note_code.value,
            note=note,
            photo_key=photo_key,
            data=data or {},
        )
    )
    aggregate = str(ticket.id)
    changed = TicketStatusChanged(
        ticket_id=aggregate,
        from_status=before.value,
        to_status=to.value,
        note_code=note_code.value,
        actor_kind=actor.value,
        actor_id=str(officer_id) if officer_id else None,
    )
    db.add(outbox_event(EventType.TICKET_STATUS_CHANGED, aggregate, changed.model_dump()))
    if to == TicketStatus.RESOLVED:
        resolved = TicketResolved(
            ticket_id=aggregate, photo_key=photo_key, reporter_count=ticket.reporter_count
        )
        db.add(outbox_event(EventType.TICKET_RESOLVED, aggregate, resolved.model_dump()))
        await queue_verify_calls(db, ticket)
    elif to == TicketStatus.REOPENED:
        reopened = TicketReopened(ticket_id=aggregate, reason=note_code.value)
        db.add(outbox_event(EventType.TICKET_REOPENED, aggregate, reopened.model_dump()))
