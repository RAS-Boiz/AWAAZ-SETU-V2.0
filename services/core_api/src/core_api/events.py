"""Writing a ticket's history and its outbox events, inside the caller's transaction."""

import uuid
from typing import Any

from awaaz_contracts.events import EventEnvelope
from awaaz_contracts.models import ActorKind, TicketEventKind
from core_api.db.models import Outbox, TicketEvent


def outbox_event(type_: str, aggregate: str, data: dict[str, Any]) -> Outbox:
    event = EventEnvelope(type=type_, data=data)
    return Outbox(aggregate_id=aggregate, type=event.type, payload=event.model_dump(mode="json"))


def history(
    ticket_id: uuid.UUID,
    kind: TicketEventKind,
    *,
    actor: ActorKind = ActorKind.SYSTEM,
    officer_id: uuid.UUID | None = None,
    **fields: Any,
) -> TicketEvent:
    return TicketEvent(
        ticket_id=ticket_id,
        kind=kind.value,
        actor_kind=actor.value,
        actor_officer_id=officer_id,
        data=fields.pop("data", {}),
        **fields,
    )
