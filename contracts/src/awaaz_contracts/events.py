"""Event envelope and stream names. Bump `version` whenever a payload shape changes."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

TICKETS_STREAM = "stream:tickets"


class EventType:
    TICKET_CREATED = "TicketCreated"
    REPORTER_JOINED = "ReporterJoined"  # data: ReporterJoined
    TICKET_PRIORITY_CHANGED = "TicketPriorityChanged"  # data: TicketPriorityChanged


class ReporterJoined(BaseModel):
    ticket_id: str
    complaint_id: str
    reporter_count: int


class TicketPriorityChanged(BaseModel):
    model_config = {"populate_by_name": True}

    ticket_id: str
    from_: str = Field(alias="from")
    to: str


class EventEnvelope(BaseModel):
    event_id: str = Field(default_factory=lambda: f"evt_{uuid4().hex}")
    type: str  # e.g. "TicketCreated"
    version: int = 1
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    trace_id: str | None = None
    data: dict[str, Any]
