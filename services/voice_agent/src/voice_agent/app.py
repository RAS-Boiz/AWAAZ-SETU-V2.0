"""Exotel media adapter and deterministic complaint-intake flow.

Audio is segmented on silence and sent to the local faster-whisper service. A ticket
is created only after an explicit DTMF confirmation (1); 2 cancels the draft.
"""

import base64
import io
import json
import logging
import struct
import wave
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from awaaz_contracts.models import CallMode, CreateComplaint
from voice_agent.intake import Intake
from voice_agent.settings import settings

logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger("voice_agent")

app = FastAPI(title="Awaaz Setu voice agent")

GREETING = (Path(__file__).parent / "assets" / "greeting.raw").read_bytes()
# 8 kHz x 16-bit mono = 16 000 bytes/s. 3200 bytes = 200 ms; keep chunks a multiple of
# 320 bytes (20 ms). Confirm the exact format in Exotel's AgentStream docs for your account.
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


async def play(ws: WebSocket, stream_sid: str | None, audio: bytes) -> None:
    for i in range(0, len(audio), CHUNK):
        await ws.send_text(media_message(stream_sid, audio[i : i + CHUNK]))


def idempotency_key(session: str) -> str:
    # Stable per session: a retried request after a timeout never creates a second complaint.
    return f"{session}-final"


async def create_complaint(session: str, caller: str | None, intake: Intake) -> None:
    body = CreateComplaint(
        session_id=session,
        caller_phone=caller or "unknown",
        category=intake.category,
        transcript=intake.transcript,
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


def _pcm_rms(audio: bytes) -> float:
    usable = len(audio) - len(audio) % 2
    if usable == 0:
        return 0.0
    samples = struct.unpack(f"<{usable // 2}h", audio[:usable])
    return float((sum(sample * sample for sample in samples) / len(samples)) ** 0.5)


def _wav(audio: bytes) -> bytes:
    result = io.BytesIO()
    with wave.open(result, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(8000)
        output.writeframes(audio[: len(audio) - len(audio) % 2])
    return result.getvalue()


async def transcribe(audio: bytes) -> str:
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{settings.speech_ai_url}/transcribe",
            files={"audio": ("utterance.wav", _wav(audio), "audio/wav")},
            data={"language": settings.speech_language},
        )
        response.raise_for_status()
        return str(response.json().get("text", "")).strip()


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
    intake = Intake()
    utterance = bytearray()
    quiet_ms = 0
    submitted = False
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
                payload = (msg.get("media") or {}).get("payload")
                if not payload:
                    continue
                try:
                    chunk = base64.b64decode(payload, validate=True)
                except ValueError:
                    log.warning("invalid media payload: session=%s", session)
                    continue
                utterance.extend(chunk)
                quiet_ms = quiet_ms + max(1, len(chunk) // 16) if _pcm_rms(chunk) < 450 else 0
                if quiet_ms >= settings.utterance_silence_ms and len(utterance) >= 4000:
                    try:
                        text = await transcribe(bytes(utterance))
                        if text:
                            intake.add_transcript(text)
                            log.info(
                                "utterance transcribed: session=%s state=%s category=%s chars=%d",
                                session,
                                intake.state,
                                intake.category.value,
                                len(text),
                            )
                        else:
                            log.info("no speech recognized: session=%s", session)
                    except httpx.HTTPError:
                        log.exception("speech service request failed: session=%s", session)
                    utterance.clear()
                    quiet_ms = 0
            elif event == "dtmf":
                digit = str((msg.get("dtmf") or {}).get("digit", ""))
                if digit == "1" and intake.confirm(True):
                    try:
                        await create_complaint(session, caller, intake)
                        submitted = True
                    except Exception:
                        log.exception("confirmed complaint submission failed: session=%s", session)
                elif digit == "2":
                    intake.confirm(False)
                log.info("dtmf handled: session=%s digit=%s state=%s", session, digit, intake.state)
            elif event == "stop":
                log.info("call stopped: session=%s call_sid=%s", session, call_sid)
                if utterance and any(utterance):
                    try:
                        text = await transcribe(bytes(utterance))
                        if text:
                            intake.add_transcript(text)
                    except httpx.HTTPError:
                        log.exception("final speech transcription failed: session=%s", session)
                break
    except WebSocketDisconnect:
        log.info("socket closed: session=%s", session)
    finally:
        if started and mode == CallMode.INTAKE.value and not submitted:
            log.info(
                "call ended without a confirmed ticket: session=%s state=%s", session, intake.state
            )
