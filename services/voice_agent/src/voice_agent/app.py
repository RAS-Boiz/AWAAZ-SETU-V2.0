"""Voice agent: telephony media adapter and deterministic complaint-intake flow.

Exotel (default) sends JSON messages: connected -> start (call details) -> many media
(base64 audio) -> dtmf (keypad) -> stop. We reply with `media` messages carrying base64 audio.

Vobiz (`?provider=vobiz`) sends start -> media -> dtmf with camelCase IDs (`streamId`,
`callId`), has no stop event (the socket just closes), and expects `playAudio` replies.
Both carry 8 kHz 16-bit mono PCM, so the same audio path serves either.

Audio is segmented on silence and sent to the speech_ai service. After each recognised
utterance the caller hears "press 1 to register, 2 to cancel"; a ticket is created only
after that explicit DTMF confirmation (1), and 2 cancels the draft.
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

from awaaz_contracts.models import CallMode, CreateComplaint, TelephonyProvider
from voice_agent.intake import Intake, IntakeState
from voice_agent.settings import settings

logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger("voice_agent")

app = FastAPI(title="Awaaz Setu voice agent")

ASSETS = Path(__file__).parent / "assets"
# Spoken prompts: 8 kHz 16-bit mono PCM (scripts/make_prompts.ps1 re-records them).
WELCOME = (ASSETS / "welcome.raw").read_bytes()
TONE = (ASSETS / "greeting.raw").read_bytes()  # "after the tone, tell us your complaint"
GREETING = WELCOME + TONE
CONFIRM_PROMPT = (ASSETS / "confirm.raw").read_bytes()
FILED_PROMPT = (ASSETS / "filed.raw").read_bytes()
CANCELLED_PROMPT = (ASSETS / "cancelled.raw").read_bytes()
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
        headers = {"Idempotency-Key": idempotency_key(session)}
        if settings.core_api_service_token:
            headers["Authorization"] = f"Bearer {settings.core_api_service_token}"
        r = await c.post(
            "/complaints",
            headers=headers,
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
    headers = {"Authorization": f"Bearer {token}"} if (token := settings.speech_team_token) else {}
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{settings.speech_ai_url}/transcribe",
            headers=headers,
            files={"audio": ("utterance.wav", _wav(audio), "audio/wav")},
            data={"language": settings.speech_language},
        )
        response.raise_for_status()
        return str(response.json().get("text", "")).strip()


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
                            await play(ws, stream_sid, CONFIRM_PROMPT, prov)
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
                        await play(ws, stream_sid, FILED_PROMPT, prov)
                    except Exception:
                        log.exception("confirmed complaint submission failed: session=%s", session)
                elif digit == "2" and intake.state == IntakeState.AWAITING_CONFIRMATION:
                    intake.confirm(False)
                    await play(ws, stream_sid, CANCELLED_PROMPT, prov)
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
