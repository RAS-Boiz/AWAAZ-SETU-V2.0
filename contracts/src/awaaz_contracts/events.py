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
    TICKET_STATUS_CHANGED = "TicketStatusChanged"  # data: TicketStatusChanged
    TICKET_RESOLVED = "TicketResolved"  # data: TicketResolved
    TICKET_REOPENED = "TicketReopened"  # data: TicketReopened
    CITIZEN_NOTIFIED = "CitizenNotified"  # data: CitizenNotified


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


# Contracts v2 events. TicketStatusChanged fires for every change; Resolved and Reopened fire
# as well so the lifecycle workflow can listen for just those.


class TicketStatusChanged(BaseModel):
    ticket_id: str
    from_status: str
    to_status: str
    note_code: str
    actor_kind: str  # officer | system | citizen
    actor_id: str | None = None


class TicketResolved(BaseModel):
    ticket_id: str
    photo_key: str | None = None
    reporter_count: int


class TicketReopened(BaseModel):
    ticket_id: str
    reason: str  # a NoteCode, e.g. citizens_disputed


class CitizenNotified(BaseModel):
    ticket_id: str
    notification_id: str
    channel: str
    template_key: str
    status: str
