"""Missed-call intake: the citizen rings our missed-call number, we call back.

- The missed call is rejected before it is answered (Vobiz <Hangup reason="busy"/> as the
  first element), so it costs the citizen nothing.
- One open callback per number; none within MISSED_CALL_COOLDOWN_MINUTES of one they
  answered; at most MISSED_CALL_DAILY_LIMIT missed calls taken from a number a day.
- The notifier calls back between MISSED_CALL_START_HOUR and MISSED_CALL_END_HOUR (India
  time; the default 0-24 is round the clock), MISSED_CALL_MAX_ATTEMPTS times,
  MISSED_CALL_RETRY_MINUTES apart. A call nobody answers within MISSED_CALL_ANSWER_TIMEOUT_S
  counts as a failed attempt.
- When they answer, the usual complaint conversation runs (the answer URL carries ?missed=).
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import NotificationStatus
from core_api.db.models import Citizen, MissedCall
from core_api.modules.auth.security import mask_phone, normalize_indian_mobile
from core_api.modules.citizens.service import (
    decrypt_phone,
    enabled,
    encrypt_phone,
    phone_hash,
)
from core_api.modules.notifications.outbound import OutboundError, place_call
from core_api.modules.notifications.service import IST
from core_api.settings import settings

log = logging.getLogger(__name__)

OPEN = (NotificationStatus.PENDING.value, NotificationStatus.SENT.value)


class Missed(StrEnum):
    """What happened to a missed call."""

    QUEUED = "queued"
    ALREADY_QUEUED = "already_queued"  # a callback to this number is already on its way
    COOLDOWN = "cooldown"  # they answered a callback a few minutes ago
    DAILY_LIMIT = "daily_limit"
    DO_NOT_CONTACT = "do_not_contact"
    INVALID_NUMBER = "invalid_number"  # not an Indian mobile (or withheld)
    NO_KEY = "no_key"  # CITIZEN_DATA_KEY is not set: the number can't be stored safely


def next_callback_time(now: datetime) -> datetime | None:
    """None if we may call back now; otherwise when the callback window next opens."""
    local = now.astimezone(IST)
    if settings.missed_call_start_hour <= local.hour < settings.missed_call_end_hour:
        return None
    opens = local.replace(hour=settings.missed_call_start_hour, minute=0, second=0, microsecond=0)
    if local.hour >= settings.missed_call_end_hour:
        opens += timedelta(days=1)
    return opens.astimezone(UTC)


async def record(
    db: AsyncSession, raw_phone: str, call_uuid: str | None, now: datetime | None = None
) -> Missed:
    """Queue a callback for a missed call, unless one of the guards says no."""
    now = now or datetime.now(UTC)
    phone = normalize_indian_mobile(raw_phone or "")
    if phone is None:
        return Missed.INVALID_NUMBER
    if not enabled():
        return Missed.NO_KEY
    key = phone_hash(phone)
    async with db.begin():
        blocked = (
            await db.execute(select(Citizen.do_not_contact).where(Citizen.phone_hash == key))
        ).scalar_one_or_none()
        if blocked:
            return Missed.DO_NOT_CONTACT
        since = now - timedelta(days=1)
        today = (
            await db.execute(
                select(func.count())
                .select_from(MissedCall)
                .where(MissedCall.phone_hash == key, MissedCall.created_at >= since)
            )
        ).scalar_one()
        if today >= settings.missed_call_daily_limit:
            return Missed.DAILY_LIMIT
        recent = now - timedelta(minutes=settings.missed_call_cooldown_minutes)
        answered = (
            await db.execute(
                select(func.count())
                .select_from(MissedCall)
                .where(
                    MissedCall.phone_hash == key,
                    MissedCall.status == NotificationStatus.DELIVERED.value,
                    MissedCall.sent_at >= recent,
                )
            )
        ).scalar_one()
        if answered:
            return Missed.COOLDOWN
        inserted = (
            await db.execute(
                insert(MissedCall)
                .values(
                    id=uuid.uuid4(),
                    phone_hash=key,
                    phone_enc=encrypt_phone(phone),
                    phone_last4=phone[-4:],
                    call_uuid=call_uuid,
                    status=NotificationStatus.PENDING.value,
                    attempts=0,
                )
                .on_conflict_do_nothing(
                    index_elements=[MissedCall.phone_hash],
                    index_where=MissedCall.status.in_(OPEN),
                )
                .returning(MissedCall.id)
            )
        ).scalar_one_or_none()
    if inserted is None:
        return Missed.ALREADY_QUEUED
    log.info("missed call queued: from=%s id=%s", mask_phone(phone), inserted)
    return Missed.QUEUED


def _retry_or_fail(m: MissedCall, now: datetime, why: str) -> None:
    m.last_error = why
    if m.attempts >= settings.missed_call_max_attempts:
        m.status = NotificationStatus.FAILED.value
        log.info("missed call given up: id=%s attempts=%d reason=%s", m.id, m.attempts, why)
    else:
        m.status = NotificationStatus.PENDING.value
        m.scheduled_at = now + timedelta(minutes=settings.missed_call_retry_minutes)


async def run_once(db: AsyncSession, now: datetime | None = None, batch: int = 5) -> int:
    """Expire unanswered callbacks, then place the ones that are due. Returns calls placed."""
    now = now or datetime.now(UTC)
    async with db.begin():
        stale = (
            await db.execute(
                select(MissedCall)
                .where(
                    MissedCall.status == NotificationStatus.SENT.value,
                    MissedCall.sent_at
                    < now - timedelta(seconds=settings.missed_call_answer_timeout_s),
                )
                .with_for_update(skip_locked=True)
            )
        ).scalars()
        for m in list(stale):
            log.info("missed-call callback unanswered: id=%s attempt=%d", m.id, m.attempts)
            _retry_or_fail(m, now, "no answer")

    placed = 0
    async with db.begin():
        due = (
            await db.execute(
                select(MissedCall)
                .where(
                    MissedCall.status == NotificationStatus.PENDING.value,
                    MissedCall.scheduled_at <= now,
                )
                .order_by(MissedCall.scheduled_at)
                .limit(batch)
                .with_for_update(skip_locked=True)
            )
        ).scalars()
        for m in list(due):
            if (opens := next_callback_time(now)) is not None:
                m.scheduled_at = opens
                log.info("missed-call callback waits for calling hours: id=%s", m.id)
                continue
            m.attempts += 1
            base = settings.public_api_base.rstrip("/")
            try:
                call_id = await place_call(
                    decrypt_phone(m.phone_enc),
                    f"{base}/telephony/vobiz/answer?missed={m.id}",
                    f"{base}/telephony/status",
                )
            except OutboundError as exc:
                log.warning("missed-call callback failed: id=%s error=%s", m.id, exc)
                _retry_or_fail(m, now, str(exc)[:300])
                continue
            m.status = NotificationStatus.SENT.value
            m.sent_at = now
            m.last_error = None
            placed += 1
            log.info(
                "missed-call callback placed: id=%s attempt=%d call=%s", m.id, m.attempts, call_id
            )
    return placed


async def answered(db: AsyncSession, missed_id: uuid.UUID, session_id: str) -> bool:
    """The citizen picked up our callback. False if there is no such missed call."""
    m = await db.get(MissedCall, missed_id, with_for_update=True)
    if m is None:
        return False
    m.status = NotificationStatus.DELIVERED.value
    m.session_id = session_id
    m.last_error = None
    return True
