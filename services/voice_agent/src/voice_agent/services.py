"""Everything the voice agent calls over HTTP: speech_ai and the Core API.

Every call has a timeout. Callers in app.py treat a failure as "nothing heard / not understood"
so the conversation goes on (a question is asked again) rather than going silent.
Tests swap `core_api_transport` / `speech_transport` for httpx.MockTransport, or monkeypatch
the functions themselves.
"""

import json
import logging
from collections import OrderedDict
from typing import Any

import httpx
from redis.asyncio import Redis

from awaaz_contracts.models import (
    CallbackReason,
    ComplaintCreated,
    CreateCallback,
    CreateComplaint,
    GeoResolveResult,
    LandmarkMatch,
    UnderstandResult,
    VerifyAnswer,
    VerifyContext,
    VerifyResponse,
)
from voice_agent.audio import to_wav
from voice_agent.lang import HINDI, TRANSCRIBED_AS_SPOKEN, text_language
from voice_agent.settings import settings

log = logging.getLogger("voice_agent")

core_api_transport: httpx.AsyncBaseTransport | None = None
speech_transport: httpx.AsyncBaseTransport | None = None

_TTS_CACHE: OrderedDict[tuple[str, str], bytes] = OrderedDict()
_TTS_CACHE_SIZE = 256  # the fixed prompts plus recent read-backs


def _core(timeout: float) -> httpx.AsyncClient:
    headers = {}
    if settings.core_api_service_token:
        headers["Authorization"] = f"Bearer {settings.core_api_service_token}"
    return httpx.AsyncClient(
        base_url=settings.core_api_url,
        headers=headers,
        timeout=timeout,
        transport=core_api_transport,
    )


def _speech(timeout: float) -> httpx.AsyncClient:
    token = settings.speech_team_token
    return httpx.AsyncClient(
        base_url=settings.speech_ai_url,
        headers={"Authorization": f"Bearer {token}"} if token else {},
        timeout=timeout,
        transport=speech_transport,
    )


async def _stt(audio: bytes, data: dict[str, str]) -> tuple[str, str]:
    async with _speech(settings.stt_timeout_s) as c:
        r = await c.post(
            "/transcribe",
            files={"audio": ("utterance.wav", to_wav(audio), "audio/wav")},
            data={"context": "bengaluru_location", **data},
        )
        r.raise_for_status()
        body = r.json()
        return str(body.get("text", "")).strip(), str(body.get("language", ""))


async def transcribe(audio: bytes, lang: str = HINDI) -> str:
    """Sarvam speech-to-text through speech_ai (which falls back to Whisper by itself).

    Hindi and English come back as spoken. Kannada, Tamil and Telugu come back in English
    (translate mode), so /understand and the landmark list work the same for every caller.
    """
    data = {"language": lang}
    if lang not in TRANSCRIBED_AS_SPOKEN:
        data["mode"] = "translate"
    text, _ = await _stt(audio, data)
    return text


async def detect_language(audio: bytes) -> tuple[str, str]:
    """(what was said, the language heard) for the language menu."""
    return await _stt(audio, {"language": "unknown", "mode": "transcribe"})


async def speak(text: str, lang: str = HINDI) -> bytes:
    """Bulbul text-to-speech as 8 kHz 16-bit mono PCM, ready to stream. Cached by text."""
    key = (lang, text)
    if (hit := _TTS_CACHE.get(key)) is not None:
        _TTS_CACHE.move_to_end(key)
        return hit
    async with _speech(settings.tts_timeout_s) as c:
        r = await c.post("/speak/pcm", json={"text": text, "language": lang})
        r.raise_for_status()
        pcm = r.content[: len(r.content) - len(r.content) % 2]
    if not pcm:
        raise ValueError("speech_ai returned no audio")
    _TTS_CACHE[key] = pcm
    if len(_TTS_CACHE) > _TTS_CACHE_SIZE:
        _TTS_CACHE.popitem(last=False)
    return pcm


async def reply(
    purpose: str,
    question: str,
    lang: str,
    caller_said: str = "",
    known: dict[str, str | bool | None] | None = None,
    need: str = "",
) -> str:
    """The next line worded by the AI; the caller falls back to the script's line on error."""
    async with _speech(settings.ai_timeout_s) as c:
        r = await c.post(
            "/phone/reply",
            json={
                "language": lang,
                "purpose": purpose,
                "question": question,
                "caller_said": caller_said[:1000],
                "known": known or {},
                "need": need,
            },
        )
        r.raise_for_status()
        return str(r.json().get("reply", "")).strip()


async def is_place(text: str) -> bool:
    """Does this answer to "where is it?" name a place? Raises when the AI can't say."""
    async with _speech(settings.ai_timeout_s) as c:
        r = await c.post("/phone/is-place", json={"text": text[:1000]})
        r.raise_for_status()
        return bool(r.json()["is_place"])


async def understand(
    text: str, collected: dict[str, object], lang: str = HINDI
) -> UnderstandResult:
    """`lang` is the caller's language; the text is in text_language(lang)."""
    async with _core(settings.understand_timeout_s) as c:
        r = await c.post(
            "/understand",
            json={"text": text, "lang": text_language(lang), "collected": collected},
        )
        r.raise_for_status()
        return UnderstandResult.model_validate(r.json())


async def resolve(
    landmark_text: str,
    precise: bool = False,
    near: LandmarkMatch | None = None,
) -> GeoResolveResult:
    """Known places for the words. `precise`: also search the map (Ola Maps) for an exact
    spot when no known place is exact, near the area `near` the caller already named."""
    body: dict[str, object] = {"landmark_text": landmark_text, "precise": precise}
    if near is not None:
        body |= {"near_lat": near.lat, "near_lng": near.lng, "near_name": near.name}
    # A map search may take up to 1.5 s on the Core API's side.
    timeout = settings.core_api_timeout_s + (settings.place_search_extra_s if precise else 0)
    async with _core(timeout) as c:
        r = await c.post("/geo/resolve", json=body)
        r.raise_for_status()
        return GeoResolveResult.model_validate(r.json())


def idempotency_key(session: str) -> str:
    # Stable per call: a retry after a timeout never files a second complaint.
    return f"{session}-submit"


async def create_complaint(body: CreateComplaint) -> ComplaintCreated:
    last: Exception | None = None
    for _ in range(2):  # one retry: the idempotency key makes it safe
        try:
            async with _core(settings.core_api_timeout_s) as c:
                r = await c.post(
                    "/complaints",
                    headers={"Idempotency-Key": idempotency_key(body.session_id)},
                    json=body.model_dump(mode="json"),
                )
                r.raise_for_status()
                return ComplaintCreated.model_validate(r.json())
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500:
                raise  # 4xx: a retry won't help
            last = exc
        except httpx.HTTPError as exc:
            last = exc
    assert last is not None
    raise last


async def request_callback(
    session: str, caller: str, reason: CallbackReason, transcript: str
) -> None:
    """Human fallback with no complaint: an officer calls back (idempotent per call)."""
    body = CreateCallback(
        session_id=session, caller_phone=caller, reason=reason, transcript=transcript
    )
    last: Exception | None = None
    for _ in range(2):
        try:
            async with _core(settings.core_api_timeout_s) as c:
                r = await c.post("/callbacks", json=body.model_dump(mode="json"))
                r.raise_for_status()
                return
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500:
                raise
            last = exc
        except httpx.HTTPError as exc:
            last = exc
    assert last is not None
    raise last


async def verify_context(session: str) -> VerifyContext:
    """What to say on a verify call (the Core API linked this session to a notification)."""
    last: Exception | None = None
    for _ in range(2):
        try:
            async with _core(settings.core_api_timeout_s) as c:
                r = await c.get(f"/notifications/session/{session}")
                r.raise_for_status()
                return VerifyContext.model_validate(r.json())
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500:
                raise
            last = exc
        except httpx.HTTPError as exc:
            last = exc
    assert last is not None
    raise last


async def verify_response(notification_id: str, response: VerifyResponse, session: str) -> None:
    """The citizen's answer (idempotent on the Core API side, so a retry is safe)."""
    body = VerifyAnswer(response=response, session_id=session)
    last: Exception | None = None
    for _ in range(2):
        try:
            async with _core(settings.core_api_timeout_s) as c:
                r = await c.post(
                    f"/notifications/{notification_id}/response", json=body.model_dump(mode="json")
                )
                r.raise_for_status()
                return
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500:
                raise
            last = exc
        except httpx.HTTPError as exc:
            last = exc
    assert last is not None
    raise last


_redis: Redis | None = None


def _session_store() -> Redis | None:
    global _redis
    if not settings.redis_url:
        return None
    if _redis is None:
        _redis = Redis.from_url(settings.redis_url, socket_timeout=1.0, socket_connect_timeout=1.0)
    return _redis


async def save_session(session: str, state: dict[str, Any]) -> None:
    """Redis `session:{id}` with a 1-hour TTL. Best effort: a Redis outage never stops a call."""
    store = _session_store()
    if store is None:
        return
    try:
        await store.set(
            f"session:{session}",
            json.dumps(state, ensure_ascii=False, default=str),
            ex=settings.session_ttl_s,
        )
    except Exception as exc:
        log.warning("session save failed: session=%s error=%s", session, exc)


async def upload_recording(session: str, audio: bytes) -> None:
    """The caller's side of the call, for officers to listen to (PUT /recordings)."""
    async with _core(30.0) as c:
        r = await c.put(
            f"/recordings/{session}", content=to_wav(audio), headers={"Content-Type": "audio/wav"}
        )
        r.raise_for_status()
