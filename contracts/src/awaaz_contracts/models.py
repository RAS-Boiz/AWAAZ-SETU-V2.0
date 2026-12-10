"""Request and response models shared by the voice agent, Core API, workers and dashboard."""

from enum import StrEnum
from typing import Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class LocationSource(StrEnum):
    NONE = "none"
    GPS = "gps"
    GEOCODED = "geocoded"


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
    place_text: str | None = Field(default=None, max_length=2000)
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_coordinate_pair(self) -> Self:
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be provided together")
        return self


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
    place_text: str | None = None
    lat: float | None = None
    lng: float | None = None
    location_source: LocationSource = LocationSource.NONE
