"""Request and response models shared by the voice agent, Core API, workers and dashboard."""

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel


class Category(StrEnum):
    POTHOLE = "pothole"
    WATER = "water"
    GARBAGE = "garbage"
    STREETLIGHT = "streetlight"
    DRAIN = "drain"
    OTHER = "other"


class CallMode(StrEnum):
    INTAKE = "intake"
    NOTIFY = "notify"
    VERIFY = "verify"
    APPEAL_CONSENT = "appeal_consent"


class TelephonyProvider(StrEnum):
    """Who carries the call. Each speaks its own WebSocket protocol to the voice agent."""

    EXOTEL = "exotel"
    VOBIZ = "vobiz"


class CreateComplaint(BaseModel):
    session_id: str
    caller_phone: str
    transcript: str = ""
    category: Category = Category.OTHER  # hard-coded in week 1; M4 fills it from week 3
    lang: str = "hi-IN"


class ComplaintCreated(BaseModel):
    complaint_id: UUID
    ticket_id: UUID
    ticket_number: str  # "AS-1001"
    is_duplicate: bool = False
    reporter_count: int = 1


class StreamUrl(BaseModel):
    url: str


class TicketSummary(BaseModel):
    id: UUID
    number: str
    category: Category
    status: str
    reporter_count: int
    created_at: str
