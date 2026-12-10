import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, Sequence, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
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


class CallSession(Base):
    __tablename__ = "call_sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    exotel_call_sid: Mapped[str | None] = mapped_column(String, index=True)
    caller_phone: Mapped[str | None] = mapped_column(String)  # week 2+: hash + encrypt
    mode: Mapped[str] = mapped_column(String, default="intake")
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
    city_id: Mapped[str] = mapped_column(String, default="demo")  # multi-city from day 1
    category: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="new")
    reporter_count: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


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
