"""Request and response models shared by the voice agent, Core API, workers and dashboard."""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class LocationSource(StrEnum):
    NONE = "none"
    GPS = "gps"
    MAP_PIN = "map_pin"
    GEOCODED = "geocoded"


class Category(StrEnum):
    POTHOLE = "pothole"
    WATER = "water"
    GARBAGE = "garbage"
    STREETLIGHT = "streetlight"
    DRAIN = "drain"
    OTHER = "other"


class Priority(StrEnum):
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


# The pilot city. Tickets, landmarks and routing rules are all keyed by city.
DEFAULT_CITY = "bengaluru"

MissingField = Literal["category", "location", "injury"]
UnderstandMethod = Literal["llm+embed", "llm+keywords", "embed+keywords", "keywords", "none"]


class CallMode(StrEnum):
    INTAKE = "intake"
    NOTIFY = "notify"
    VERIFY = "verify"
    APPEAL_CONSENT = "appeal_consent"


class TelephonyProvider(StrEnum):
    """Who carries the call. Each speaks its own WebSocket protocol to the voice agent."""

    EXOTEL = "exotel"
    VOBIZ = "vobiz"


class CallbackReason(StrEnum):
    """Why the voice agent handed a call to a person ("our staff will call you in 30 minutes")."""

    NOT_UNDERSTOOD = "not_understood"
    SILENCE = "silence"
    CORRECTIONS = "corrections"  # the read-back was still wrong after two corrections
    SYSTEM_ERROR = "system_error"  # the Core API was slow or down
    TOO_LONG = "too_long"


class CallbackStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"


class UnderstandRequest(BaseModel):
    text: str = Field(max_length=4000)
    lang: str = "hi-IN"
    collected: dict[str, Any] = {}  # fields already known in this call


class UnderstandResult(BaseModel):
    category: Category | None
    injury: bool | None
    emergency: bool = False
    landmark_text: str | None
    summary_en: str
    confidence: float = Field(ge=0, le=1)
    method: UnderstandMethod
    missing_fields: list[MissingField]


class GeoResolveRequest(BaseModel):
    landmark_text: str = Field(max_length=2000)
    city_id: str = DEFAULT_CITY


class LandmarkMatch(BaseModel):
    landmark_id: int
    name: str
    ward_id: str
    lat: float
    lng: float
    score: float  # 0..100 fuzzy score
    kind: Literal["landmark", "area"] = "landmark"  # an area is too coarse to group on


class GeoResolveResult(BaseModel):
    matches: list[LandmarkMatch]  # 0 = unknown, 1 = resolved, 2+ = ask which one


class CreateComplaint(BaseModel):
    """Extended in contracts v1. New fields have defaults so week-1 callers keep working."""

    session_id: str
    caller_phone: str
    transcript: str = ""
    category: Category = Category.OTHER
    lang: str = "hi-IN"
    injury: bool = False
    emergency: bool = False
    summary_en: str = ""
    landmark_id: int | None = None  # None -> no exact place: the ticket needs review
    landmark_text: str | None = Field(default=None, max_length=2000)  # what the caller said
    needs_review: bool = False  # the agent gave up (human fallback) or was unsure
    # Human fallback: also log a callback for an officer, in the same transaction.
    callback_reason: CallbackReason | None = None
    # Browser intake: free-text place and/or GPS.
    place_text: str | None = Field(default=None, max_length=2000)
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    accuracy_m: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    location_source: LocationSource | None = None

    @model_validator(mode="after")
    def validate_coordinate_pair(self) -> Self:
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be provided together")
        if self.location_source not in {None, LocationSource.GPS, LocationSource.MAP_PIN}:
            raise ValueError("Only device locations and map pins can be submitted")
        if self.lat is None and (self.location_source is not None or self.accuracy_m is not None):
            raise ValueError("Location metadata requires coordinates")
        if self.location_source == LocationSource.MAP_PIN and self.accuracy_m is not None:
            raise ValueError("Device accuracy only applies to GPS")
        return self


class ComplaintCreated(BaseModel):
    complaint_id: UUID
    ticket_id: UUID
    ticket_number: str  # "AS-1001"
    is_duplicate: bool = False
    reporter_count: int = 1
    # Defaults keep idempotency responses stored before contracts v1 readable.
    department: str = ""
    deadline_at: datetime | None = None
    priority: Priority = Priority.NORMAL


class CreateCallback(BaseModel):
    """A callback with no complaint (the caller said nothing usable)."""

    session_id: str = Field(min_length=1, max_length=200)
    caller_phone: str = ""
    reason: CallbackReason
    transcript: str = Field(default="", max_length=20000)


class CallbackItem(BaseModel):
    id: UUID
    session_id: str
    caller_phone: str | None
    reason: CallbackReason
    transcript: str | None
    status: CallbackStatus
    created_at: datetime
    due_at: datetime  # created_at + 30 minutes: what the caller was promised
    ticket_id: UUID | None = None
    ticket_number: str | None = None
    done_at: datetime | None = None
    done_by: str | None = None  # officer name
    note: str | None = None


class CallbackUpdate(BaseModel):
    status: CallbackStatus
    note: str | None = Field(default=None, max_length=2000)


class StreamUrl(BaseModel):
    url: str


class WardIdentity(BaseModel):
    corporation: str
    number: int
    name: str
    name_kn: str


class WardSummary(WardIdentity):
    boundary_version: str


class WardStatus(StrEnum):
    IDENTIFIED = "identified"
    VERIFICATION_NEEDED = "verification_needed"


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
    priority: Priority = Priority.NORMAL
    department: str | None = None
    deadline_at: str | None = None
    summary_en: str | None = None
    needs_review: bool = False
    injury: bool = False
    emergency: bool = False
    landmark_name: str | None = None
    ward_id: str | None = None
    ward_status: WardStatus = WardStatus.VERIFICATION_NEEDED
    ward: WardSummary | None = None
    suggested_wards: list[WardIdentity] = Field(default_factory=list)


class ReporterView(BaseModel):
    complaint_id: UUID
    created_at: str
    lang: str
    transcript: str
    summary_en: str | None = None
    landmark_text: str | None = None
    caller: str  # masked: officers see the last 4 digits until roles exist
    injury: bool = False
    has_recording: bool = False


class TicketDetail(TicketSummary):
    reporters: list[ReporterView] = []


class TicketLocationUpdate(BaseModel):
    """An officer places a needs-review ticket: pick a landmark or drop a pin."""

    landmark_id: int | None = None
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode="after")
    def landmark_or_point(self) -> Self:
        has_point = self.lat is not None and self.lng is not None
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be provided together")
        if (self.landmark_id is None) == (not has_point):
            raise ValueError("give either landmark_id or lat/lng")
        return self


class LandmarkInfo(BaseModel):
    id: int
    name: str
    kind: Literal["landmark", "area"]
    ward_id: str
    lat: float
    lng: float


class RecordingUrl(BaseModel):
    url: str
    expires_at: datetime
