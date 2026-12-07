"""Event envelope and stream names. Bump `version` whenever a payload shape changes."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

TICKETS_STREAM = "stream:tickets"


class EventType:
    TICKET_CREATED = "TicketCreated"


class EventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: f"evt_{uuid4().hex}")
    type: str  # e.g. "TicketCreated"
    version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trace_id: str | None = None
    data: dict[str, Any]
