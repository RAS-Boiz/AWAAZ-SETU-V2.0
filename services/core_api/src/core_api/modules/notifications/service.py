"""Verify calls after a ticket is resolved.

Each citizen who reported the ticket gets a call: "is it really fixed? press 1 or 2".
- Calls go out only between NOTIFY_START_HOUR and NOTIFY_END_HOUR, India time.
- An unanswered call (no answer from the voice agent within NOTIFY_ANSWER_TIMEOUT_S) counts as
  a failed attempt; after NOTIFY_MAX_ATTEMPTS attempts, NOTIFY_RETRY_MINUTES apart, it fails.
- The first "not fixed" reopens the ticket at once and stops the other calls of that round.
- The ticket closes when every call of the round has ended, at least one citizen confirmed the
  fix, and nobody disputed it.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.events import CitizenNotified, EventType
from awaaz_contracts.models import (
    ActorKind,
    NoteCode,
    NotificationStatus,
    TemplateKey,
    TicketEventKind,
    TicketStatus,
    VerifyContext,
    VerifyResponse,
)
from core_api.db.models import (
    CallSession,
    Citizen,
    MessageTemplate,
    Notification,
    Ticket,
)
from core_api.events import history, outbox_event
from core_api.modules.citizens.service import decrypt_phone
from core_api.modules.lifecycle.transitions import current_status, transition
from core_api.modules.notifications.outbound import OutboundError, place_call
from core_api.settings import settings

log = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))  # no daylight saving in India
OUTSTANDING = (NotificationStatus.PENDING.value, NotificationStatus.SENT.value)


def next_calling_time(now: datetime) -> datetime | None:
    """None if calls may go out now; otherwise when the calling window next opens."""
    local = now.astimezone(IST)
    if settings.notify_start_hour <= local.hour < settings.notify_end_hour:
        return None
    opens = local.replace(hour=settings.notify_start_hour, minute=0, second=0, microsecond=0)
    if local.hour >= settings.notify_end_hour:
        opens += timedelta(days=1)
    return opens.astimezone(UTC)


def _notified(n: Notification, stage: str, actor: ActorKind = ActorKind.SYSTEM, **data: object):  # type: ignore[no-untyped-def]
    return history(
        n.ticket_id,
        TicketEventKind.CITIZEN_NOTIFIED,
        actor=actor,
        data={"stage": stage, "notification_id": str(n.id), "round": n.round, **data},
    )


async def _maybe_close(db: AsyncSession, ticket: Ticket, round_: int) -> None:
    """Close once the round is over with at least one "fixed" and no "not fixed"."""
    if current_status(ticket) != TicketStatus.RESOLVED:
        return
    rows = (
        await db.execute(
            select(Notification.status, Notification.response).where(
                Notification.ticket_id == ticket.id, Notification.round == round_
            )
        )
    ).all()
    if any(status in OUTSTANDING for status, _ in rows):
        return
    responses = [r for _, r in rows]
    if (
        VerifyResponse.DISPUTED.value in responses
        or VerifyResponse.CONFIRMED.value not in responses
    ):
        return  # nobody answered: the officer decides
    confirmed = responses.count(VerifyResponse.CONFIRMED.value)
    await transition(
        db,
        ticket,
        TicketStatus.CLOSED,
        NoteCode.CITIZENS_CONFIRMED,
        actor=ActorKind.CITIZEN,
        data={"confirmed": confirmed, "calls": len(rows)},
    )


async def _give_up_or_retry(db: AsyncSession, n: Notification, now: datetime, why: str) -> None:
    n.last_error = why
    if n.attempts >= settings.notify_max_attempts:
        n.status = NotificationStatus.FAILED.value
        db.add(_notified(n, "failed", attempts=n.attempts, reason=why))
        ticket = await db.get(Ticket, n.ticket_id, with_for_update=True)
        if ticket is not None:
            await db.flush()
            await _maybe_close(db, ticket, n.round)
    else:
        n.status = NotificationStatus.PENDING.value
        n.scheduled_at = now + timedelta(minutes=settings.notify_retry_minutes)


async def run_once(db: AsyncSession, now: datetime | None = None, batch: int = 5) -> int:
    """Expire unanswered calls, then place the calls that are due. Returns calls placed."""
    now = now or datetime.now(UTC)
    async with db.begin():
        stale = (
            await db.execute(
                select(Notification)
                .where(
                    Notification.status == NotificationStatus.SENT.value,
                    Notification.response.is_(None),
                    Notification.sent_at
                    < now - timedelta(seconds=settings.notify_answer_timeout_s),
                )
                .with_for_update(skip_locked=True)
            )
        ).scalars()
        for n in list(stale):
            log.info("verify call unanswered: notification=%s attempt=%d", n.id, n.attempts)
            await _give_up_or_retry(db, n, now, "no answer")

    placed = 0
    async with db.begin():
        due = (
            await db.execute(
                select(Notification, Ticket.status, Citizen)
                .join(Ticket, Ticket.id == Notification.ticket_id)
                .join(Citizen, Citizen.id == Notification.citizen_id)
                .where(
                    Notification.status == NotificationStatus.PENDING.value,
                    Notification.scheduled_at <= now,
                )
                .order_by(Notification.scheduled_at)
                .limit(batch)
                .with_for_update(of=Notification, skip_locked=True)
            )
        ).all()
        for n, ticket_status, citizen in due:
            if ticket_status != TicketStatus.RESOLVED.value or citizen.do_not_contact:
                n.status = NotificationStatus.SKIPPED.value
                continue
            if (opens := next_calling_time(now)) is not None:
                n.scheduled_at = opens
                log.info("verify call waits for calling hours: notification=%s", n.id)
                continue
            n.attempts += 1
            base = settings.public_api_base.rstrip("/")
            try:
                call_id = await place_call(
                    decrypt_phone(citizen.phone_enc),
                    f"{base}/telephony/vobiz/answer?notification={n.id}",
                    f"{base}/telephony/status",
                )
            except OutboundError as exc:
                log.warning("verify call failed: notification=%s error=%s", n.id, exc)
                await _give_up_or_retry(db, n, now, str(exc)[:300])
                continue
            n.status = NotificationStatus.SENT.value
            n.sent_at = now
            n.last_error = None
            db.add(_notified(n, "calling", attempt=n.attempts, call_id=call_id))
            placed += 1
            log.info("verify call placed: notification=%s attempt=%d", n.id, n.attempts)
    return placed


async def _template(db: AsyncSession, key: TemplateKey, lang: str) -> str:
    for want in (lang, "hi-IN"):
        body = (
            await db.execute(
                select(MessageTemplate.body)
                .where(
                    MessageTemplate.key == key.value,
                    MessageTemplate.lang == want,
                    MessageTemplate.channel == "voice",
                    MessageTemplate.active.is_(True),
                )
                .order_by(MessageTemplate.version.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if body:
            return body
    raise LookupError(f"no template {key.value}")


CALL_LANGUAGES = {"hi-IN", "en-IN", "kn-IN", "ta-IN", "te-IN"}


async def context_for_session(db: AsyncSession, session_id: str) -> VerifyContext | None:
    call = await db.get(CallSession, session_id)
    if call is None or call.notification_id is None:
        return None
    n = await db.get(Notification, call.notification_id)
    ticket = await db.get(Ticket, n.ticket_id) if n else None
    if n is None or ticket is None:
        return None
    # The language the citizen last reported in; the agent speaks these five.
    lang = n.lang if n.lang in CALL_LANGUAGES else "hi-IN"
    return VerifyContext(
        notification_id=n.id,
        ticket_number=f"AS-{ticket.number}",
        department=ticket.department or "",
        lang=lang,
        intro=await _template(db, TemplateKey.NOTIFY_RESOLVED, lang),
        question=await _template(db, TemplateKey.VERIFY_QUESTION, lang),
    )


async def link_session(db: AsyncSession, notification_id: uuid.UUID, session_id: str) -> None:
    await db.execute(
        update(Notification).where(Notification.id == notification_id).values(session_id=session_id)
    )


async def record_response(
    db: AsyncSession, notification_id: uuid.UUID, response: VerifyResponse, session_id: str
) -> bool:
    """The citizen's answer. False if the notification doesn't exist. Repeats are ignored."""
    async with db.begin():
        n = await db.get(Notification, notification_id, with_for_update=True)
        if n is None:
            return False
        if n.response is not None:
            return True
        ticket = await db.get(Ticket, n.ticket_id, with_for_update=True)
        assert ticket is not None
        n.response = response.value
        n.status = NotificationStatus.DELIVERED.value
        n.session_id = session_id
        db.add(_notified(n, "answered", ActorKind.CITIZEN, response=response.value))
        done = CitizenNotified(
            ticket_id=str(ticket.id),
            notification_id=str(n.id),
            channel=n.channel,
            template_key=n.template_key,
            status=response.value,
        )
        db.add(outbox_event(EventType.CITIZEN_NOTIFIED, str(ticket.id), done.model_dump()))
        if current_status(ticket) != TicketStatus.RESOLVED:
            return True  # an officer already moved it on
        if response == VerifyResponse.DISPUTED:
            await transition(
                db,
                ticket,
                TicketStatus.REOPENED,
                NoteCode.CITIZENS_DISPUTED,
                actor=ActorKind.CITIZEN,
                data={"session_id": session_id},
            )
            await db.execute(  # the question is settled: don't ring the others
                update(Notification)
                .where(
                    Notification.ticket_id == ticket.id,
                    Notification.round == n.round,
                    Notification.status == NotificationStatus.PENDING.value,
                )
                .values(status=NotificationStatus.SKIPPED.value)
            )
        else:
            await db.flush()
            await _maybe_close(db, ticket, n.round)
    return True


async def outstanding(db: AsyncSession) -> int:
    return (
        await db.execute(
            select(func.count())
            .select_from(Notification)
            .where(Notification.status.in_(OUTSTANDING))
        )
    ).scalar_one()
