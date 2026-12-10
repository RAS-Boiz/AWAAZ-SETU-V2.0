"""Week-1 voice agent: speaks the telephony providers' WebSocket protocols by hand.

Exotel (default) sends JSON messages: connected -> start (call details) -> many media
(base64 audio) -> dtmf (keypad) -> stop. We reply with `media` messages carrying base64 audio.

Vobiz (`?provider=vobiz`) sends start -> media -> dtmf with camelCase IDs (`streamId`,
`callId`), has no stop event (the socket just closes), and expects `playAudio` replies.
Both carry 8 kHz 16-bit mono PCM, so the same greeting plays on either.

No Pipecat or AI yet: play a pre-recorded greeting, then create one hard-coded complaint
when the call ends. Week 2 replaces the `media` branch with VAD -> STT -> dialogue -> TTS.
"""

import base64
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from awaaz_contracts.models import CallMode, Category, CreateComplaint, TelephonyProvider
from voice_agent.settings import settings

logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger("voice_agent")

app = FastAPI(title="Awaaz Setu voice agent")

GREETING = (Path(__file__).parent / "assets" / "greeting.raw").read_bytes()
# 8 kHz x 16-bit mono = 16 000 bytes/s. 3200 bytes = 200 ms. Exotel requires every chunk
# we send to be a multiple of 320 bytes and at least 3.2 KB, otherwise audio can gap.
CHUNK = 3200
# Vobiz asks for 20-60 ms frames: 960 bytes = 60 ms at 8 kHz 16-bit (a multiple of 320).
VOBIZ_CHUNK = 960

# Tests swap this for an httpx.MockTransport.
core_api_transport: httpx.AsyncBaseTransport | None = None


def chunk_size(provider: TelephonyProvider = TelephonyProvider.EXOTEL) -> int:
    return VOBIZ_CHUNK if provider is TelephonyProvider.VOBIZ else CHUNK


def media_message(
    stream_sid: str | None, audio: bytes, provider: TelephonyProvider = TelephonyProvider.EXOTEL
) -> str:
    payload = base64.b64encode(audio).decode()
    if provider is TelephonyProvider.VOBIZ:
        return json.dumps(
            {
                "event": "playAudio",
                "streamId": stream_sid,
                "media": {"contentType": "audio/x-l16", "sampleRate": 8000, "payload": payload},
            }
        )
    return json.dumps({"event": "media", "stream_sid": stream_sid, "media": {"payload": payload}})


def pad_to_chunk(audio: bytes, chunk: int = CHUNK) -> bytes:
    """Pads with silence so the last chunk is a full chunk too (any recording length works)."""
    return audio + b"\x00" * (-len(audio) % chunk)


async def play(
    ws: WebSocket,
    stream_sid: str | None,
    audio: bytes,
    provider: TelephonyProvider = TelephonyProvider.EXOTEL,
) -> None:
    chunk = chunk_size(provider)
    audio = pad_to_chunk(audio, chunk)
    for i in range(0, len(audio), chunk):
        await ws.send_text(media_message(stream_sid, audio[i : i + chunk], provider))


def parse_start(
    msg: dict[str, Any], provider: TelephonyProvider
) -> tuple[str | None, str | None, str | None]:
    """(stream id, call id, caller) from a `start` message. Verify on the first real call."""
    start = msg.get("start") or {}
    if provider is TelephonyProvider.VOBIZ:
        # Vobiz's start has no caller number; the Core API stored it from the answer URL.
        return start.get("streamId") or msg.get("streamId"), start.get("callId"), None
    return (
        msg.get("stream_sid") or start.get("stream_sid"),
        start.get("call_sid"),
        start.get("from"),
    )


def idempotency_key(session: str) -> str:
    # Stable per session: a retried request after a timeout never creates a second complaint.
    return f"{session}-final"


async def create_complaint(session: str, caller: str | None) -> None:
    body = CreateComplaint(
        session_id=session,
        caller_phone=caller or "unknown",
        category=Category.POTHOLE,  # week 1: hard-coded
        transcript="(week 1 test call)",
    )
    async with httpx.AsyncClient(
        base_url=settings.core_api_url,
        timeout=settings.core_api_timeout_s,
        transport=core_api_transport,
    ) as c:
        r = await c.post(
            "/complaints",
            headers={"Idempotency-Key": idempotency_key(session)},
            json=body.model_dump(mode="json"),
        )
        r.raise_for_status()
        log.info("complaint created: session=%s ticket=%s", session, r.json()["ticket_number"])


@app.get("/healthz")
async def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.websocket("/ws")
async def exotel_stream(
    ws: WebSocket,
    session: str,
    mode: str = CallMode.INTAKE.value,
    provider: str = TelephonyProvider.EXOTEL.value,
) -> None:
    await ws.accept()
    try:
        prov = TelephonyProvider(provider)
    except ValueError:
        log.warning("unknown provider %r, using exotel", provider)
        prov = TelephonyProvider.EXOTEL
    stream_sid: str | None = None
    call_sid: str | None = None
    caller: str | None = None
    started = False
    try:
        while True:
            msg: dict[str, Any] = json.loads(await ws.receive_text())
            event = msg.get("event")
            if event == "start":
                started = True
                stream_sid, call_sid, caller = parse_start(msg, prov)
                log.info(
                    "call started: session=%s provider=%s mode=%s call_sid=%s start_keys=%s",
                    session,
                    prov.value,
                    mode,
                    call_sid,
                    sorted(msg.get("start") or {}),
                )
                await play(ws, stream_sid, GREETING, prov)
            elif event == "media":
                pass  # week 2: feed to VAD + speech-to-text
            elif event == "dtmf":
                log.info("dtmf: session=%s dtmf=%s", session, msg.get("dtmf"))
            elif event == "stop":
                log.info("call stopped: session=%s call_sid=%s", session, call_sid)
                break
    except WebSocketDisconnect:
        log.info("socket closed: session=%s", session)
    finally:
        if started and mode == CallMode.INTAKE.value:
            try:
                await create_complaint(session, caller)
            except Exception:
                # Week 2+: persist the draft in Redis and retry / call back.
                log.exception("failed to create complaint for session %s", session)
