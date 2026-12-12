import uuid
from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Sequence,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import UserDefinedType


class GeographyPoint(UserDefinedType[str]):
    cache_ok = True

    def get_col_spec(self, **kw: Any) -> str:
        return "geography(Point, 4326)"


class WardBoundary(UserDefinedType[str]):
    cache_ok = True

    def get_col_spec(self, **kw: Any) -> str:
        return "geometry(MultiPolygon, 4326)"


class Base(DeclarativeBase):
    pass


ticket_seq = Sequence("ticket_number_seq", start=1001)

EMBEDDING_DIM = 384  # paraphrase-multilingual-MiniLM-L12-v2


class CallSession(Base):
    __tablename__ = "call_sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    exotel_call_sid: Mapped[str | None] = mapped_column(String, index=True)
    caller_phone: Mapped[str | None] = mapped_column(String)  # week 2+: hash + encrypt
    mode: Mapped[str] = mapped_column(String, default="intake")
    # Verify/notify calls: the notification this call delivers.
    notification_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notifications.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MissedCall(Base):
    """A missed call to our missed-call number: we call the citizen back (with retries)."""

    __tablename__ = "missed_calls"
    __table_args__ = (Index("ix_missed_calls_status_scheduled", "status", "scheduled_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    phone_hash: Mapped[str] = mapped_column(String, index=True)
    phone_enc: Mapped[str] = mapped_column(Text)
    phone_last4: Mapped[str] = mapped_column(String)
    call_uuid: Mapped[str | None] = mapped_column(String)  # the provider's ID of the missed call
    status: Mapped[str] = mapped_column(String, default="pending")  # NotificationStatus
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    session_id: Mapped[str | None] = mapped_column(String)  # the call they answered
    last_error: Mapped[str | None] = mapped_column(Text)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Ticket(Base):
    __tablename__ = "tickets"
    # Fetch server-generated values (number, created_at) with RETURNING on flush, so async
    # code never triggers a lazy load.
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number: Mapped[int] = mapped_column(
        Integer, server_default=ticket_seq.next_value(), unique=True
    )
    city_id: Mapped[str] = mapped_column(String, default="bengaluru")  # multi-city from day 1
    category: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="new")
    reporter_count: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Contracts v1: routing, priority, place and meaning (for grouping).
    department: Mapped[str | None] = mapped_column(String)
    officer_title: Mapped[str | None] = mapped_column(String)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    priority: Mapped[str] = mapped_column(String, default="normal", server_default="normal")
    injury: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    emergency: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    summary_en: Mapped[str | None] = mapped_column(Text)
    ward_id: Mapped[str | None] = mapped_column(String)
    landmark_id: Mapped[int | None] = mapped_column(ForeignKey("landmarks.id"))
    location: Mapped[str | None] = mapped_column(GeographyPoint())
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    # A GBA ward decided by a landmark or an officer (awaaz_contracts.WardSource). When NULL,
    # the ward comes from the first report's GPS fix or map pin (see tickets/api.py).
    ward_corporation: Mapped[str | None] = mapped_column(Text)
    ward_number: Mapped[int | None] = mapped_column(Integer)
    ward_source: Mapped[str | None] = mapped_column(Text)


class Complaint(Base):
    __tablename__ = "complaints"
    __table_args__ = (Index("ix_complaints_location", "location", postgresql_using="gist"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tickets.id"), index=True)
    session_id: Mapped[str] = mapped_column(String)
    caller_phone: Mapped[str] = mapped_column(String)  # week 2+: hash + encrypt
    transcript: Mapped[str] = mapped_column(Text, default="")
    location_text: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(GeographyPoint())
    location_source: Mapped[str] = mapped_column(String, server_default="none")
    location_accuracy_m: Mapped[float | None] = mapped_column(Float)
    lang: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    injury: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    emergency: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    summary_en: Mapped[str | None] = mapped_column(Text)
    landmark_id: Mapped[int | None] = mapped_column(ForeignKey("landmarks.id"))
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIM), nullable=True)
    # Contracts v2: who called. NULL for complaints filed before citizens existed (until the
    # backfill runs) or while CITIZEN_DATA_KEY is unset.
    citizen_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("citizens.id", ondelete="SET NULL"), index=True
    )


class Landmark(Base):
    __tablename__ = "landmarks"
    __table_args__ = (UniqueConstraint("city_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city_id: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String, default="landmark")  # landmark | area
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    ward_id: Mapped[str] = mapped_column(String)
    location: Mapped[str] = mapped_column(GeographyPoint())


class RoutingRule(Base):
    __tablename__ = "routing_rules"
    __table_args__ = (UniqueConstraint("city_id", "category", "ward_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    city_id: Mapped[str] = mapped_column(String)
    category: Mapped[str] = mapped_column(String)
    ward_id: Mapped[str | None] = mapped_column(String)  # NULL = any ward
    department: Mapped[str] = mapped_column(String)
    officer_title: Mapped[str] = mapped_column(String)
    deadline_days: Mapped[int] = mapped_column(Integer)
    deadline_days_if_injury: Mapped[int] = mapped_column(Integer)


class TicketReporter(Base):
    __tablename__ = "ticket_reporters"

    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tickets.id"), primary_key=True)
    complaint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("complaints.id"), primary_key=True, unique=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BengaluruWard(Base):
    __tablename__ = "bengaluru_wards"
    __table_args__ = (Index("ix_bengaluru_wards_boundary", "boundary", postgresql_using="gist"),)

    corporation: Mapped[str] = mapped_column(Text, primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    name_kn: Mapped[str] = mapped_column(Text)
    boundary_version: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    boundary: Mapped[str] = mapped_column(WardBoundary())


class Outbox(Base):
    __tablename__ = "outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    aggregate_id: Mapped[str] = mapped_column(String)
    type: Mapped[str] = mapped_column(String)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Officer(Base):
    __tablename__ = "officers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String, unique=True)  # stored lower-cased
    name: Mapped[str] = mapped_column(String)
    password_hash: Mapped[str] = mapped_column(String)
    # admin | supervisor | ward_officer | callback_agent (awaaz_contracts.OfficerRole)
    role: Mapped[str] = mapped_column(String, default="ward_officer")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OfficerWard(Base):
    """A ward an officer covers (ward officers see only these wards' tickets)."""

    __tablename__ = "officer_wards"

    officer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("officers.id", ondelete="CASCADE"), primary_key=True
    )
    corporation: Mapped[str] = mapped_column(Text, primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)


class AuthSession(Base):
    """A signed-in officer (cookie) or a phone-verified citizen (bearer token).

    Only a SHA-256 of the token is stored, so a database leak does not leak live sessions.
    """

    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String)  # officer | citizen
    officer_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("officers.id", ondelete="CASCADE"), index=True
    )
    phone: Mapped[str | None] = mapped_column(String)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PhoneVerification(Base):
    __tablename__ = "phone_verifications"
    __table_args__ = (Index("ix_phone_verifications_phone_created", "phone", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    phone: Mapped[str] = mapped_column(String)
    code_hash: Mapped[str] = mapped_column(String)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Callback(Base):
    """Human fallback: the voice agent promised "our staff will call you within 30 minutes"."""

    __tablename__ = "callbacks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[str] = mapped_column(String, unique=True)  # one callback per call
    caller_phone: Mapped[str | None] = mapped_column(String)
    reason: Mapped[str] = mapped_column(String)
    transcript: Mapped[str | None] = mapped_column(Text)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String, default="pending")  # pending | done
    note: Mapped[str | None] = mapped_column(Text)
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("officers.id", ondelete="SET NULL")
    )
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Citizen(Base):
    """One person, keyed by phone. The number is never stored in plain text here: a keyed
    hash finds the row, and an encrypted copy lets outbound calls dial it."""

    __tablename__ = "citizens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    phone_hash: Mapped[str] = mapped_column(String, unique=True)
    phone_enc: Mapped[str] = mapped_column(Text)
    phone_last4: Mapped[str] = mapped_column(String)  # for screens: "•••• 2345"
    lang: Mapped[str] = mapped_column(String, default="hi-IN")  # the language they last used
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TicketEvent(Base):
    """A ticket's history: every status change, new reporter, priority change and message."""

    __tablename__ = "ticket_events"
    __table_args__ = (Index("ix_ticket_events_ticket_created", "ticket_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String)  # TicketEventKind
    actor_kind: Mapped[str] = mapped_column(String, default="system")  # ActorKind
    actor_officer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("officers.id", ondelete="SET NULL")
    )
    from_status: Mapped[str | None] = mapped_column(String)
    to_status: Mapped[str | None] = mapped_column(String)
    note_code: Mapped[str | None] = mapped_column(String)
    note: Mapped[str | None] = mapped_column(Text)
    photo_key: Mapped[str | None] = mapped_column(String)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MessageTemplate(Base):
    """What notify/verify calls (and later SMS/WhatsApp) say, per language and channel.
    Placeholders: {ticket} (spoken ticket number), {department}."""

    __tablename__ = "message_templates"
    __table_args__ = (UniqueConstraint("key", "lang", "channel", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String)  # TemplateKey
    lang: Mapped[str] = mapped_column(String)  # hi-IN, kn-IN, ...
    channel: Mapped[str] = mapped_column(String, default="voice")  # NotificationChannel
    version: Mapped[int] = mapped_column(Integer, default=1)
    body: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Notification(Base):
    """One message to one citizen about one ticket, across its attempts."""

    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_status_scheduled", "status", "scheduled_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tickets.id", ondelete="CASCADE"), index=True
    )
    citizen_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("citizens.id", ondelete="CASCADE")
    )
    template_key: Mapped[str] = mapped_column(String)
    lang: Mapped[str] = mapped_column(String)
    channel: Mapped[str] = mapped_column(String, default="voice")
    status: Mapped[str] = mapped_column(String, default="pending")  # NotificationStatus
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # e.g. "notify_resolved:<ticket>:<citizen>:2" so a retried workflow never sends twice.
    dedupe_key: Mapped[str] = mapped_column(String, unique=True)
    session_id: Mapped[str | None] = mapped_column(String)  # the last outbound call
    response: Mapped[str | None] = mapped_column(String)  # VerifyResponse
    round: Mapped[int] = mapped_column(Integer, default=1, server_default="1")  # nth resolve
    last_error: Mapped[str | None] = mapped_column(Text)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
