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
    GEOCODED = "geocoded"  # an approximate area point found after filing
    PLACE_SEARCH = "place_search"  # a spot found on the map during the call (Ola Maps)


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
    PLACE_UNCLEAR = "place_unclear"  # no exact spot after the place asks: an officer calls back
    NOISY_LINE = "noisy_line"  # the line was too noisy or unclear to hear the caller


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
    # precise: when the landmark list has no exact place, also search the map (Ola Maps)
    # for a spot, biased towards `near` (the area the caller already named).
    precise: bool = False
    near_lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    near_lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    near_name: str | None = Field(default=None, max_length=200)  # added to the map search


class LandmarkMatch(BaseModel):
    landmark_id: int
    name: str
    ward_id: str
    lat: float
    lng: float
    score: float  # 0..100 fuzzy score
    kind: Literal["landmark", "area"] = "landmark"  # an area is too coarse to group on


class PlacePoint(BaseModel):
    """A specific spot (shop, building, bus stop, ...) found by a map search."""

    name: str
    address: str = ""
    lat: float
    lng: float
    accuracy_m: float = Field(ge=0)


class GeoResolveResult(BaseModel):
    matches: list[LandmarkMatch]  # 0 = unknown, 1 = resolved, 2+ = ask which one
    point: PlacePoint | None = None  # only when asked for (precise) and found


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
        allowed = {None, LocationSource.GPS, LocationSource.MAP_PIN, LocationSource.PLACE_SEARCH}
        if self.location_source not in allowed:
            raise ValueError("Only device locations, map pins and map searches can be submitted")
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


class WardSource(StrEnum):
    """How a ticket's ward was decided."""

    AUTO = "auto"  # the first report's GPS fix or map pin, clear of the ward's edge
    LANDMARK = "landmark"  # the known landmark the caller named
    OFFICER = "officer"  # a supervisor chose it, or an officer pinned the ticket


class WardRef(BaseModel):
    corporation: Literal["Central", "East", "North", "South", "West"]
    number: int = Field(ge=1, le=200)


class TicketWardUpdate(WardRef):
    """A supervisor assigns a ticket to a ward (e.g. one of the suggested wards)."""


class OfficerRole(StrEnum):
    ADMIN = "admin"  # everything, plus managing officer accounts
    SUPERVISOR = "supervisor"  # every ward; assigns tickets to wards
    WARD_OFFICER = "ward_officer"  # tickets in their own wards
    CALLBACK_AGENT = "callback_agent"  # the callbacks queue only


class OfficerView(BaseModel):
    id: UUID
    email: str
    name: str
    role: OfficerRole
    is_active: bool = True
    wards: list[WardIdentity] = Field(default_factory=list)


class OfficerUpdate(BaseModel):
    """An admin changes an officer's role and/or wards (the full list replaces the old one)."""

    role: OfficerRole | None = None
    wards: list[WardRef] | None = Field(default=None, max_length=400)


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
    location_accuracy_m: float | None = None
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
    ward_source: WardSource | None = None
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


# ---------------------------------------------------------------------------------------------
# Contracts v2: ticket lifecycle, citizens, notifications and outbound calls.
# ---------------------------------------------------------------------------------------------


class TicketStatus(StrEnum):
    NEW = "new"
    ACKNOWLEDGED = "acknowledged"  # an officer has seen it
    IN_PROGRESS = "in_progress"  # work has started
    RESOLVED = "resolved"  # the officer says it's fixed (with a photo); citizens verify next
    CLOSED = "closed"  # citizens confirmed the fix, or nobody disputed it in time
    REOPENED = "reopened"  # citizens said it isn't fixed, or an appeal succeeded
    REJECTED = "rejected"  # not a civic issue, a duplicate, or impossible to locate


# Which status can follow which. Anything else is refused with 409.
ALLOWED_TRANSITIONS: dict[TicketStatus, frozenset[TicketStatus]] = {
    TicketStatus.NEW: frozenset(
        {TicketStatus.ACKNOWLEDGED, TicketStatus.IN_PROGRESS, TicketStatus.REJECTED}
    ),
    TicketStatus.ACKNOWLEDGED: frozenset({TicketStatus.IN_PROGRESS, TicketStatus.REJECTED}),
    TicketStatus.IN_PROGRESS: frozenset({TicketStatus.RESOLVED}),
    TicketStatus.RESOLVED: frozenset({TicketStatus.CLOSED, TicketStatus.REOPENED}),
    TicketStatus.REOPENED: frozenset({TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED}),
    TicketStatus.CLOSED: frozenset({TicketStatus.REOPENED}),
    TicketStatus.REJECTED: frozenset(),
}

# Tickets in these states still accept new reporters (grouping).
OPEN_STATUSES = frozenset(
    {
        TicketStatus.NEW,
        TicketStatus.ACKNOWLEDGED,
        TicketStatus.IN_PROGRESS,
        TicketStatus.REOPENED,
    }
)


def can_transition(current: TicketStatus, new: TicketStatus) -> bool:
    return new in ALLOWED_TRANSITIONS[current]


class NoteCode(StrEnum):
    """Preset notes an officer picks when changing a status (the dashboard's dropdown)."""

    CREW_ASSIGNED = "crew_assigned"
    WORK_STARTED = "work_started"
    MATERIAL_AWAITED = "material_awaited"
    WAITING_OTHER_DEPARTMENT = "waiting_other_department"
    FIXED = "fixed"
    FIXED_TEMPORARILY = "fixed_temporarily"
    DUPLICATE = "duplicate"
    NOT_CIVIC_ISSUE = "not_civic_issue"
    CANNOT_LOCATE = "cannot_locate"
    CITIZENS_CONFIRMED = "citizens_confirmed"  # set by the verify campaign
    CITIZENS_DISPUTED = "citizens_disputed"  # set by the verify campaign
    OTHER = "other"  # needs a written note


class StatusChange(BaseModel):
    """PATCH /tickets/{id}/status. Resolving needs a photo (422 without one)."""

    status: TicketStatus
    note_code: NoteCode
    note: str | None = Field(default=None, max_length=1000)
    photo_key: str | None = Field(default=None, max_length=300)  # from the photo upload

    @model_validator(mode="after")
    def other_needs_text(self) -> Self:
        if self.note_code == NoteCode.OTHER and not (self.note or "").strip():
            raise ValueError("note_code 'other' needs a written note")
        return self


class TicketEventKind(StrEnum):
    CREATED = "created"
    REPORTER_JOINED = "reporter_joined"
    STATUS_CHANGED = "status_changed"
    PRIORITY_CHANGED = "priority_changed"
    LOCATION_SET = "location_set"
    CITIZEN_NOTIFIED = "citizen_notified"
    WARD_SET = "ward_set"


class ActorKind(StrEnum):
    OFFICER = "officer"
    SYSTEM = "system"  # workflows and the voice agent
    CITIZEN = "citizen"


class TicketEventView(BaseModel):
    """One line of a ticket's history on the dashboard."""

    id: int
    kind: TicketEventKind
    created_at: datetime
    actor_kind: ActorKind
    actor_name: str | None = None  # officer name
    from_status: TicketStatus | None = None
    to_status: TicketStatus | None = None
    note_code: NoteCode | None = None
    note: str | None = None
    has_photo: bool = False
    photo_url: str | None = None  # signed, valid for an hour
    data: dict[str, Any] = {}


class PhotoUploaded(BaseModel):
    """POST /tickets/{id}/photos: pass photo_key to the status change."""

    photo_key: str


class NotificationChannel(StrEnum):
    VOICE = "voice"
    SMS = "sms"
    WHATSAPP = "whatsapp"


class NotificationStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"  # handed to the provider / call placed
    DELIVERED = "delivered"  # answered call, or delivery receipt
    FAILED = "failed"  # out of attempts
    SKIPPED = "skipped"  # do-not-contact, quiet hours expired, or no phone


class TemplateKey(StrEnum):
    """What a notification says. Rows in message_templates per language and channel."""

    NOTIFY_IN_PROGRESS = "notify_in_progress"
    NOTIFY_RESOLVED = "notify_resolved"
    VERIFY_QUESTION = "verify_question"


class CreateSession(BaseModel):
    """POST /sessions: a workflow asks for an outbound call to a citizen about a ticket."""

    citizen_id: UUID
    ticket_id: UUID
    mode: CallMode
    template_key: TemplateKey | None = None
    notification_id: UUID | None = None  # lets call status callbacks update the notification


class SessionCreated(BaseModel):
    session_id: str
    stream_url: str


class VerifyResponse(StrEnum):
    CONFIRMED = "confirmed"  # pressed 1 / said yes: it is fixed
    DISPUTED = "disputed"  # pressed 2 / said no: it is not fixed


class VerifyContext(BaseModel):
    """GET /notifications/session/{session_id}: what a verify call says, for the voice agent."""

    notification_id: UUID
    ticket_number: str  # "AS-1005"
    department: str
    lang: str
    intro: str  # template notify_resolved, placeholders unfilled: {ticket}, {department}
    question: str  # template verify_question


class VerifyAnswer(BaseModel):
    """POST /notifications/{id}/response from the voice agent."""

    response: VerifyResponse
    session_id: str = Field(max_length=200)
