"""Exotel-facing endpoints (M1). No conversation logic lives here: sessions and webhooks only."""

import logging
from uuid import UUID, uuid4
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import CallMode, StreamUrl, TelephonyProvider
from core_api.db.models import CallSession, Notification
from core_api.db.session import get_session
from core_api.modules.missed_calls import service as missed_calls
from core_api.modules.notifications.service import link_session
from core_api.settings import settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/telephony", tags=["telephony"])


async def _params(request: Request) -> dict[str, str]:
    """Query string plus form body: providers send either, depending on GET or POST."""
    params = dict(request.query_params)
    if request.method == "POST":
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})
    return params


async def _new_session(
    db: AsyncSession,
    call_sid: str | None,
    caller: str | None,
    mode: CallMode = CallMode.INTAKE,
    notification_id: UUID | None = None,
) -> str:
    sid = f"sess_{uuid4().hex[:12]}"
    async with db.begin():
        db.add(
            CallSession(
                id=sid,
                # Column predates Vobiz; it holds the provider's call ID for either provider.
                exotel_call_sid=call_sid,
                caller_phone=caller,
                mode=mode.value,
                notification_id=notification_id,
            )
        )
        if notification_id is not None:
            await link_session(db, notification_id, sid)
    return sid


def _uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _voice_url(sid: str, provider: TelephonyProvider, mode: CallMode = CallMode.INTAKE) -> str:
    url = f"{settings.voice_wss_base}?session={sid}&mode={mode.value}"
    if provider is not TelephonyProvider.EXOTEL:  # Exotel is the voice agent's default
        url += f"&provider={provider.value}"
    return url


@router.get("/stream-url", response_model=StreamUrl)
async def stream_url(request: Request, db: AsyncSession = Depends(get_session)) -> StreamUrl:
    """Called by Exotel's Voicebot applet (dynamic URL) to learn where to stream audio."""
    q = dict(request.query_params)
    # Log parameter *names* once so we can map Exotel's real names; never log phone numbers.
    log.info("exotel stream-url params: keys=%s call_sid=%s", sorted(q), q.get("CallSid"))
    sid = await _new_session(db, q.get("CallSid"), q.get("CallFrom") or q.get("From"))
    return StreamUrl(url=_voice_url(sid, TelephonyProvider.EXOTEL))


@router.api_route("/vobiz/answer", methods=["GET", "POST"])
async def vobiz_answer(request: Request, db: AsyncSession = Depends(get_session)) -> Response:
    """Vobiz application's answer URL: open a two-way audio stream to the voice agent."""
    p = await _params(request)
    # Vobiz doesn't document the answer-URL parameter names; log the keys on the first call.
    call_sid = p.get("CallUUID") or p.get("CallUuid") or p.get("call_uuid")
    log.info("vobiz answer params: keys=%s call_uuid=%s", sorted(p), call_sid)
    # The citizen is "From" on a call they make, but "To" on a call we place to them.
    outbound = (p.get("Direction") or "").lower() == "outbound"
    citizen = p.get("To") if outbound else p.get("From") or p.get("from")
    # Our verify calls carry ?notification=<id> on the answer URL.
    notification = _uuid(p.get("notification"))
    if notification is not None:
        async with db.begin():
            if await db.get(Notification, notification) is None:
                log.warning("vobiz answer: unknown notification %s", notification)
                notification = None
    mode = CallMode.VERIFY if outbound and notification else CallMode.INTAKE
    linked = notification if mode == CallMode.VERIFY else None
    sid = await _new_session(db, call_sid, citizen, mode, linked)
    # Our call back after a missed call carries ?missed=<id>: the citizen picked up.
    if mode == CallMode.INTAKE and (missed := _uuid(p.get("missed"))) is not None:
        async with db.begin():
            if not await missed_calls.answered(db, missed, sid):
                log.warning("vobiz answer: unknown missed call %s", missed)
    ws_url = escape(_voice_url(sid, TelephonyProvider.VOBIZ, mode))  # '&' must be '&amp;' in XML
    # One number for calls and missed calls: ring a few seconds before picking up (unbilled);
    # hanging up meanwhile is a missed call (see call_status).
    ring = settings.missed_call_ring_s if not outbound else 0
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        + (f'  <Wait length="{ring}"/>\n' if ring > 0 else "")
        + '  <Stream bidirectional="true" audioTrack="inbound" keepCallAlive="true"'
        f' contentType="audio/x-l16;rate=8000">{ws_url}</Stream>\n'
        "</Response>\n"
    )
    return Response(content=xml, media_type="application/xml")


# Rejects the call before it is answered, so the caller is not charged (Vobiz: "Place Hangup
# first to reject a call without billing it"). "busy" sounds like an engaged line.
REJECT_XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<Response>\n  <Hangup reason="busy"/>\n</Response>\n'
)


@router.api_route("/vobiz/missed", methods=["GET", "POST"])
async def vobiz_missed(request: Request, db: AsyncSession = Depends(get_session)) -> Response:
    """Answer URL of the missed-call number: reject unanswered, then queue a call back."""
    p = await _params(request)
    call_sid = p.get("CallUUID") or p.get("CallUuid") or p.get("call_uuid")
    try:
        outcome = await missed_calls.record(db, p.get("From") or p.get("from") or "", call_sid)
        log.info("missed call: call_uuid=%s outcome=%s", call_sid, outcome)
    except Exception:  # the caller must hear "busy" whatever happens here
        log.exception("missed call not recorded: call_uuid=%s", call_sid)
    return Response(content=REJECT_XML, media_type="application/xml")


UNANSWERED = {"cancel", "canceled", "cancelled", "no-answer", "busy", "timeout"}


def never_answered(p: dict[str, str]) -> bool:
    """Did this call end before it was answered? Only clear signs count: a cancelled or
    unanswered status, nothing billed, or an empty answer time."""
    status = (p.get("CallStatus") or p.get("Status") or "").lower()
    if status in UNANSWERED:
        return True
    if p.get("BillDuration", "").strip() == "0":
        return True
    return "AnswerTime" in p and not p["AnswerTime"].strip()


@router.api_route("/status", methods=["GET", "POST"])
async def call_status(request: Request, db: AsyncSession = Depends(get_session)) -> dict[str, bool]:
    """Exotel Passthru / Vobiz hangup callback: logged; with MISSED_CALL_RING_S on, an incoming
    call that hung up before we picked up is a missed call, and we call back."""
    params = await _params(request)
    call_sid = params.get("CallSid") or params.get("CallUUID")
    log.info(
        "call status: call_sid=%s status=%s hangup=%s by=%s duration=%s bill=%s keys=%s",
        call_sid,
        params.get("Status") or params.get("CallStatus"),
        params.get("HangupCauseName") or params.get("HangupCause"),
        params.get("HangupSource"),
        params.get("Duration"),
        params.get("BillDuration"),
        sorted(params),
    )
    inbound = (params.get("Direction") or "inbound").lower() != "outbound"
    if settings.missed_call_ring_s > 0 and call_sid and inbound and never_answered(params):
        try:
            await _missed_while_ringing(db, call_sid, params)
        except Exception:
            log.exception("missed call not recorded: call_uuid=%s", call_sid)
    return {"ok": True}


async def _missed_while_ringing(db: AsyncSession, call_sid: str, p: dict[str, str]) -> None:
    async with db.begin():
        session = (
            await db.execute(
                select(CallSession)
                .where(
                    CallSession.exotel_call_sid == call_sid,
                    CallSession.mode == CallMode.INTAKE.value,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        caller = session.caller_phone if session is not None else None
    if session is None:  # not a call that rang our number (our own unanswered calls have none)
        return
    outcome = await missed_calls.record(db, caller or p.get("From") or "", call_sid)
    log.info("missed call (hung up while ringing): call_uuid=%s outcome=%s", call_sid, outcome)
