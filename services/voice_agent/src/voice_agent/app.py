"""Week-1 voice agent: speaks Exotel's bidirectional WebSocket protocol by hand.

Exotel sends JSON messages: connected -> start (call details) -> many media (base64 audio)
-> dtmf (keypad) -> stop. We reply with `media` messages carrying base64 audio.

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

from awaaz_contracts.models import CallMode, Category, CreateComplaint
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

# Tests swap this for an httpx.MockTransport.
core_api_transport: httpx.AsyncBaseTransport | None = None


def media_message(stream_sid: str | None, audio: bytes) -> str:
    return json.dumps(
        {
            "event": "media",
            "stream_sid": stream_sid,
            "media": {"payload": base64.b64encode(audio).decode()},
        }
    )


def pad_to_chunk(audio: bytes) -> bytes:
    """Pads with silence so the last chunk is a full CHUNK too (any recording length works)."""
    return audio + b"\x00" * (-len(audio) % CHUNK)


async def play(ws: WebSocket, stream_sid: str | None, audio: bytes) -> None:
    audio = pad_to_chunk(audio)
    for i in range(0, len(audio), CHUNK):
        await ws.send_text(media_message(stream_sid, audio[i : i + CHUNK]))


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
async def exotel_stream(ws: WebSocket, session: str, mode: str = CallMode.INTAKE.value) -> None:
    await ws.accept()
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
                # Exotel field names: verify against the first real `start` message.
                start = msg.get("start") or {}
                stream_sid = msg.get("stream_sid") or start.get("stream_sid")
                call_sid = start.get("call_sid")
                caller = start.get("from")
                log.info(
                    "call started: session=%s mode=%s call_sid=%s start_keys=%s",
                    session,
                    mode,
                    call_sid,
                    sorted(start),
                )
                await play(ws, stream_sid, GREETING)
            elif event == "media":
                pass  # week 2: feed to VAD + speech-to-text
            elif event == "dtmf":
                log.info("dtmf: session=%s digit=%s", session, (msg.get("dtmf") or {}).get("digit"))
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
