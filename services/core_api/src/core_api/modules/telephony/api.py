"""Exotel-facing endpoints (M1). No conversation logic lives here: sessions and webhooks only."""

import logging
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import CallMode, StreamUrl
from core_api.db.models import CallSession
from core_api.db.session import get_session
from core_api.settings import settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/telephony", tags=["telephony"])


@router.get("/stream-url", response_model=StreamUrl)
async def stream_url(request: Request, db: AsyncSession = Depends(get_session)) -> StreamUrl:
    """Called by Exotel's Voicebot applet (dynamic URL) to learn where to stream audio."""
    q = dict(request.query_params)
    # Log parameter *names* once so we can map Exotel's real names; never log phone numbers.
    log.info("exotel stream-url params: keys=%s call_sid=%s", sorted(q), q.get("CallSid"))
    sid = f"sess_{uuid4().hex[:12]}"
    async with db.begin():
        db.add(
            CallSession(
                id=sid,
                exotel_call_sid=q.get("CallSid"),
                caller_phone=q.get("CallFrom") or q.get("From"),
                mode=CallMode.INTAKE.value,
            )
        )
    return StreamUrl(url=f"{settings.voice_wss_base}?session={sid}&mode={CallMode.INTAKE.value}")


@router.api_route("/status", methods=["GET", "POST"])
async def call_status(request: Request) -> dict[str, bool]:
    """Passthru applet / status callback. Week 1: log only; week 7 turns this into events."""
    params = dict(request.query_params)
    if request.method == "POST":
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})
    log.info(
        "exotel call status: call_sid=%s status=%s keys=%s",
        params.get("CallSid"),
        params.get("Status") or params.get("CallStatus"),
        sorted(params),
    )
    return {"ok": True}
