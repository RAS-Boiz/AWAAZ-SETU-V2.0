"""Exotel-facing endpoints (M1). No conversation logic lives here: sessions and webhooks only."""

import logging
from uuid import uuid4
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import CallMode, StreamUrl, TelephonyProvider
from core_api.db.models import CallSession
from core_api.db.session import get_session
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


async def _new_session(db: AsyncSession, call_sid: str | None, caller: str | None) -> str:
    sid = f"sess_{uuid4().hex[:12]}"
    async with db.begin():
        db.add(
            CallSession(
                id=sid,
                # Column predates Vobiz; it holds the provider's call ID for either provider.
                exotel_call_sid=call_sid,
                caller_phone=caller,
                mode=CallMode.INTAKE.value,
            )
        )
    return sid


def _voice_url(sid: str, provider: TelephonyProvider) -> str:
    url = f"{settings.voice_wss_base}?session={sid}&mode={CallMode.INTAKE.value}"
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
    sid = await _new_session(db, call_sid, citizen)
    ws_url = escape(_voice_url(sid, TelephonyProvider.VOBIZ))  # '&' must be '&amp;' in XML
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        '  <Stream bidirectional="true" audioTrack="inbound" keepCallAlive="true"'
        f' contentType="audio/x-l16;rate=8000">{ws_url}</Stream>\n'
        "</Response>\n"
    )
    return Response(content=xml, media_type="application/xml")


@router.api_route("/status", methods=["GET", "POST"])
async def call_status(request: Request) -> dict[str, bool]:
    """Exotel Passthru / Vobiz hangup callback. Week 1: log only; week 7 turns these into events."""
    params = await _params(request)
    log.info(
        "call status: call_sid=%s status=%s hangup=%s by=%s duration=%s",
        params.get("CallSid") or params.get("CallUUID"),
        params.get("Status") or params.get("CallStatus"),
        params.get("HangupCauseName") or params.get("HangupCause"),
        params.get("HangupSource"),
        params.get("Duration"),
    )
    return {"ok": True}
