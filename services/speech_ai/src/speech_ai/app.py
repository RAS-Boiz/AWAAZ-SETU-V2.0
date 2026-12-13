"""HTTP adapter around faster-whisper. Model loading is lazy and reused."""

import asyncio
import base64
import io
import json
import logging
import tempfile
import wave
from pathlib import Path
from secrets import compare_digest
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from faster_whisper import WhisperModel
from pydantic import BaseModel, Field

from awaaz_contracts.bengaluru import SPEECH_KEYTERMS
from speech_ai.settings import settings

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)
app = FastAPI(title="Awaaz Setu Local Speech AI", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)
model: WhisperModel | None = None
model_lock = asyncio.Lock()
SARVAM_API = "https://api.sarvam.ai"
sarvam_transport: httpx.AsyncBaseTransport | None = None  # tests swap in a MockTransport

if settings.speech_require_team_token and not settings.speech_team_token.strip():
    raise RuntimeError("SPEECH_TEAM_TOKEN is required")


def require_team_token(authorization: Annotated[str, Header()] = "") -> None:
    token = settings.speech_team_token
    if token and not compare_digest(authorization.encode(), f"Bearer {token}".encode()):
        raise HTTPException(status_code=401, detail="Invalid team token")


class DialogueRequest(BaseModel):
    language: str = "en-IN"
    step: str
    issue: str = ""
    location: str = ""
    injury: bool | None = None
    citizen_text: str


class DialogueResult(BaseModel):
    category: str = "other"
    location: str = ""
    injury: bool | None = None
    emergency: bool = False
    intent: str = "answer"
    confidence: float = Field(ge=0, le=1)
    reply: str


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=3500)
    language: str = "en-IN"


class Transcription(BaseModel):
    text: str
    language: str
    language_probability: float
    duration_seconds: float
    provider: str = "faster-whisper"


async def get_model() -> WhisperModel:
    global model
    if model is None:
        async with model_lock:
            if model is None:
                model = await asyncio.to_thread(
                    WhisperModel,
                    settings.model_name,
                    device=settings.model_device,
                    compute_type=settings.compute_type,
                    download_root=settings.model_cache,
                )
    return model


@app.get("/healthz")
async def healthz() -> dict[str, str | bool]:
    return {
        "ok": True,
        "model_loaded": model is not None,
        "model": settings.model_name,
        "sarvam_configured": bool(settings.sarvam_api_key),
    }


@app.post("/dialogue", response_model=DialogueResult, dependencies=[Depends(require_team_token)])
async def dialogue(request: DialogueRequest) -> DialogueResult:
    """Interpret one turn and suggest a reply; the app still gates all writes."""
    if not settings.sarvam_api_key:
        return DialogueResult(
            confidence=0.0,
            reply="",
        )
    schema = {
        "type": "object",
        "properties": {
            "category": {
                "type": "string",
                "enum": ["pothole", "water", "garbage", "streetlight", "drain", "other"],
            },
            "location": {"type": "string"},
            "injury": {"type": ["boolean", "null"]},
            "emergency": {"type": "boolean"},
            "intent": {"type": "string", "enum": ["answer", "yes", "no", "unclear"]},
            "confidence": {"type": "number"},
            "reply": {"type": "string"},
        },
        "required": [
            "category",
            "location",
            "injury",
            "emergency",
            "intent",
            "confidence",
            "reply",
        ],
        "additionalProperties": False,
    }
    step_guidance = {
        "issue": "Ask what civic problem the citizen wants to report. Do not ask for location yet.",
        "place": (
            "Ask only where the reported problem is. Request a nearby landmark, street, "
            "or area. Do not ask them to repeat the problem."
        ),
        "injury": (
            "Ask only whether anyone was injured. Do not ask again for the problem or location."
        ),
        "confirm": (
            "Read back the known problem, location, and injury answer, then ask for a clear "
            "yes or no. Do not introduce facts that the citizen did not provide."
        ),
    }.get(request.step, "Ask one short question for the next missing detail.")
    system = (
        "You are the multilingual intake assistant for Awaaz Setu, a civic complaint service. "
        "Understand the citizen's meaning across Indian languages, native scripts, and "
        "code-mixed speech. Keep the conversation in the requested language; do not ask the "
        "citizen to switch languages. "
        "Use simple, natural wording and ask only one short question at a time. If a transcript is "
        "unclear, ask the citizen to repeat or clarify instead of guessing or inventing facts. "
        "The supplied step is authoritative: "
        + step_guidance
        + " "
        + (
            "For English, use clear conversational Indian English, short sentences, familiar "
            "words, and no bureaucratic jargon. "
            if request.language == "en-IN"
            else ""
        )
        + "Understand this turn in context. Ask only for the next missing item: problem, location, "
        "whether anyone was injured, then read back the captured facts and ask for explicit "
        "confirmation. Never say "
        "a ticket was filed. Set emergency true for fire, electrocution, fallen live wires or "
        "immediate danger; reply that they should call India's 112 emergency number. Return only "
        "the required JSON, with a short reply in the requested language."
    )
    payload = {
        "model": settings.sarvam_chat_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(request.model_dump(), ensure_ascii=False)},
        ],
        "temperature": 0.1,
        "max_tokens": 220,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "awaaz_intake_turn", "strict": True, "schema": schema},
        },
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=2.0)) as client:
            response = await client.post(
                f"{SARVAM_API}/v2/chat/completions",
                headers={"api-subscription-key": settings.sarvam_api_key},
                json=payload,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            if not content:
                raise ValueError("Sarvam returned an empty completion")
            return DialogueResult.model_validate_json(content)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.exception("Sarvam dialogue request failed")
        raise HTTPException(
            status_code=502, detail="AI assistant is temporarily unavailable"
        ) from exc


# ---------------------------------------------------------------- the phone agent's wording
# The voice agent's script decides what happens on a call (what to ask, when to file); these
# two endpoints only make it sound natural: /phone/reply words the next line from what the
# caller just said, /phone/is-place says whether an answer to "where is it?" is a place at all.
PHONE_LANGUAGES = {
    "hi-IN": "Hindi (Devanagari script)",
    "en-IN": "simple Indian English",
    "kn-IN": "Kannada (Kannada script)",
    "ta-IN": "Tamil (Tamil script)",
    "te-IN": "Telugu (Telugu script)",
}
PhonePurpose = Literal[
    "ask_issue", "ask_location", "ask_injury", "not_understood", "confirm", "fix_issue",
    "fix_location",
]  # fmt: skip
PHONE_GUIDANCE: dict[str, str] = {
    "ask_issue": "Ask what civic problem they want to report.",
    "ask_location": (
        "Ask where exactly the problem is: a well-known place nearby (a signal, temple, bus "
        "stop, school, main road) and the area."
    ),
    "ask_injury": (
        "Ask whether anyone got hurt because of this problem. Tell them they can say yes or "
        "no, or press 1 for yes and 2 for no."
    ),
    "not_understood": (
        "The caller's last words did not give `need`. Acknowledge them in a few kind words, "
        "then ask again, more clearly, for `need` and nothing else, with a short example. "
        "If they said they don't know the place, reassure them and ask for the road or area."
    ),
    "confirm": (
        "Say back the complaint in one short sentence, using only `known`: the problem and the "
        "place, and that someone was hurt or nobody was hurt only when `injured` is true or "
        "false (when it is null, say nothing about injuries). Begin with 'you are reporting', "
        "said in the call language. Write the place exactly as it is in `known` (same words, "
        "same English letters; never translate, shorten or change it, and add no other place). "
        "Write only that one statement, ending with a full stop. "
        "Do not ask anything, and do not mention confirming, keys, or yes and no."
    ),
    "fix_issue": "The caller said the problem was wrong. Ask them to tell the problem again.",
    "fix_location": "The caller said the place was wrong. Ask them where it is again.",
}


PHONE_NEEDS: dict[str, str] = {
    "issue": (
        "what kind of problem it is (for example a pothole, no water supply, garbage, a "
        "streetlight, a blocked drain or flooding). Do NOT ask where it is"
    ),
    "location": "where the problem is: a landmark, road or area",
    "injury": "whether anyone was hurt (yes or no)",
    "confirm": "whether the complaint said back to them is correct",
}


class PhoneReplyRequest(BaseModel):
    language: str = "hi-IN"
    purpose: PhonePurpose
    need: Literal["", "issue", "location", "injury", "confirm"] = ""
    question: str = Field(default="", max_length=1000)  # the script's own line, for meaning
    caller_said: str = Field(default="", max_length=1000)
    known: dict[str, str | bool | None] = Field(default_factory=dict)


class PhoneReply(BaseModel):
    reply: str


class IsPlaceRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class IsPlace(BaseModel):
    is_place: bool


async def _sarvam_json(system: str, user: str, schema: dict[str, object], max_tokens: int) -> str:
    """One strict-JSON chat completion; the caller validates the content."""
    payload = {
        "model": settings.sarvam_chat_model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "awaaz_phone", "strict": True, "schema": schema},
        },
    }
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(4.0, connect=2.0), transport=sarvam_transport
    ) as client:
        response = await client.post(
            f"{SARVAM_API}/v2/chat/completions",
            headers={"api-subscription-key": settings.sarvam_api_key},
            json=payload,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        if not content:
            raise ValueError("Sarvam returned an empty completion")
        return str(content)


@app.post("/phone/reply", response_model=PhoneReply, dependencies=[Depends(require_team_token)])
async def phone_reply(request: PhoneReplyRequest) -> PhoneReply:
    """The agent's next line on a phone call, worded naturally. 502: use the script's line."""
    if not settings.sarvam_api_key:
        raise HTTPException(status_code=503, detail="SARVAM_API_KEY is not set")
    language = PHONE_LANGUAGES.get(request.language, PHONE_LANGUAGES["hi-IN"])
    system = (
        "You are the voice of Awaaz Setu, a phone line where citizens of Bengaluru report civic "
        "problems. Your words are read aloud by text-to-speech on a phone call. "
        f"Write ONLY in {language}"
        + (
            " (English words only: never Hindi or Hinglish written in English letters)"
            if request.language == "en-IN"
            else ""
        )
        + ". Sound like a warm, polite person, not a machine: 1 or 2 "
        "short sentences, at most 30 words, plain spoken words, no lists, symbols or emoji. "
        "When the caller just said something, react to it briefly and naturally (do not repeat "
        "it word for word, and add no details they did not give). "
        "`caller_said` may be an English translation of what they said; "
        "`known` holds the facts so far (in English). "
        "Never say the complaint is registered, filed or recorded; never give a ticket number, "
        "deadline or promise; never invent facts; ask only one question. "
        "Your task now: " + PHONE_GUIDANCE[request.purpose] + " "
        "`question` is the fixed line you are replacing: keep its meaning. "
        'Return only JSON: {"reply": "..."}.'
    )
    schema = {
        "type": "object",
        "properties": {"reply": {"type": "string"}},
        "required": ["reply"],
        "additionalProperties": False,
    }
    fields = request.model_dump(exclude={"language", "need"})
    if request.need:
        fields["need"] = PHONE_NEEDS[request.need]
    user = json.dumps(fields, ensure_ascii=False)
    try:
        content = await _sarvam_json(system, user, schema, max_tokens=220)
        reply = PhoneReply.model_validate_json(content)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("phone reply failed: %s", exc)
        raise HTTPException(status_code=502, detail="AI reply unavailable") from exc
    return PhoneReply(reply=" ".join(reply.reply.split()))


@app.post("/phone/is-place", response_model=IsPlace, dependencies=[Depends(require_team_token)])
async def phone_is_place(request: IsPlaceRequest) -> IsPlace:
    """Does an answer to "where is the problem?" name or describe a place? 502: don't know."""
    if not settings.sarvam_api_key:
        raise HTTPException(status_code=503, detail="SARVAM_API_KEY is not set")
    system = (
        "A caller to a civic complaint line in Bengaluru was asked where the problem is. "
        "Decide whether their answer names or describes a place: a landmark, road, street, "
        "cross or main, area, layout, block, building, shop, school, temple, signal, bus stop, "
        "or 'near my house in X'. Answer false for a person's name, a greeting, 'I don't know', "
        "a question, a description of the problem without any place, or unrelated talk. "
        'Return only JSON: {"is_place": true|false}.'
    )
    schema = {
        "type": "object",
        "properties": {"is_place": {"type": "boolean"}},
        "required": ["is_place"],
        "additionalProperties": False,
    }
    try:
        content = await _sarvam_json(system, request.text, schema, max_tokens=30)
        return IsPlace.model_validate_json(content)
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("phone is-place failed: %s", exc)
        raise HTTPException(status_code=502, detail="AI check unavailable") from exc


@app.post("/speak", dependencies=[Depends(require_team_token)])
async def speak(request: SpeakRequest) -> Response:
    """Return Sarvam Bulbul audio when configured; otherwise report key-not-set."""
    if not settings.sarvam_api_key:
        raise HTTPException(
            status_code=503, detail="SARVAM_API_KEY is not set; use browser speech fallback"
        )
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=2.0)) as client:
            response = await client.post(
                f"{SARVAM_API}/text-to-speech/stream",
                headers={"api-subscription-key": settings.sarvam_api_key},
                json={
                    "text": request.text,
                    "language_code": request.language,
                    "model": settings.sarvam_tts_model,
                    "output_audio_codec": "mp3",
                },
            )
            response.raise_for_status()
            return Response(content=response.content, media_type="audio/mpeg")
    except httpx.HTTPError as exc:
        log.exception("Sarvam speech synthesis failed")
        raise HTTPException(
            status_code=502, detail="Speech synthesis is temporarily unavailable"
        ) from exc


class SpeakPcmRequest(SpeakRequest):
    sample_rate: Literal[8000, 16000] = 8000


@app.post("/speak/pcm", dependencies=[Depends(require_team_token)])
async def speak_pcm(request: SpeakPcmRequest) -> Response:
    """Bulbul speech as raw 16-bit mono PCM at `sample_rate`: ready for a phone stream."""
    if not settings.sarvam_api_key:
        raise HTTPException(status_code=503, detail="SARVAM_API_KEY is not set")
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=2.0), transport=sarvam_transport
        ) as client:
            response = await client.post(
                f"{SARVAM_API}/text-to-speech",
                headers={"api-subscription-key": settings.sarvam_api_key},
                json={
                    "text": request.text,
                    "target_language_code": request.language,
                    "model": settings.sarvam_tts_model,
                    "speech_sample_rate": request.sample_rate,
                },
            )
            response.raise_for_status()
            with wave.open(io.BytesIO(base64.b64decode(response.json()["audios"][0]))) as w:
                if (w.getframerate(), w.getsampwidth(), w.getnchannels()) != (
                    request.sample_rate,
                    2,
                    1,
                ):
                    raise ValueError(
                        f"unexpected audio: {w.getframerate()} Hz, {w.getsampwidth() * 8}-bit, "
                        f"{w.getnchannels()} channels"
                    )
                pcm = w.readframes(w.getnframes())
    except (httpx.HTTPError, KeyError, IndexError, ValueError, wave.Error, EOFError) as exc:
        log.exception("Sarvam phone speech synthesis failed")
        raise HTTPException(
            status_code=502, detail="Speech synthesis is temporarily unavailable"
        ) from exc
    return Response(content=pcm, media_type=f"audio/L16;rate={request.sample_rate};channels=1")


@app.post("/transcribe", response_model=Transcription, dependencies=[Depends(require_team_token)])
async def transcribe(
    audio: Annotated[UploadFile, File()],
    language: str | None = Form(default=None),
    context: str | None = Form(default=None),
    mode: Literal["transcribe", "translate"] | None = Form(default=None),
) -> Transcription:
    """Prefer Sarvam Saaras when configured; otherwise use local faster-whisper.

    mode=translate returns English whatever was spoken (the phone agent uses it for
    Kannada, Tamil and Telugu callers); mode=transcribe returns the language as spoken.
    """
    suffix = Path(audio.filename or "audio.wav").suffix or ".wav"
    data = await audio.read(settings.max_audio_bytes + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Audio file is empty")
    if len(data) > settings.max_audio_bytes:
        raise HTTPException(status_code=413, detail="Audio file exceeds the 20 MB limit")

    bengaluru_location = context == "bengaluru_location"
    try:
        if settings.sarvam_api_key:
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=3.0)) as client:
                    transcription_data = {"model": "saaras:v4", "mode": mode or "transcribe"}
                    if bengaluru_location and mode is None:
                        transcription_data["mode"] = "codemix"
                        transcription_data["keyterms"] = json.dumps(
                            SPEECH_KEYTERMS, ensure_ascii=False
                        )
                    # Saaras detects the language when no code is supplied. This
                    # is used for the first turn of an automatically detected call.
                    if language and language.lower() not in {"unknown", "auto"}:
                        transcription_data["language_code"] = language
                    response = await client.post(
                        f"{SARVAM_API}/speech-to-text",
                        headers={"api-subscription-key": settings.sarvam_api_key},
                        data=transcription_data,
                        # Sarvam accepts audio/webm, but rejects the browser's
                        # audio/webm;codecs=opus MIME parameter.
                        files={
                            "file": (
                                audio.filename or "utterance.webm",
                                data,
                                (audio.content_type or "audio/webm").split(";")[0],
                            )
                        },
                    )
                    if response.is_error:
                        log.warning(
                            "Sarvam STT rejected audio: status=%d body=%s",
                            response.status_code,
                            response.text[:1000],
                        )
                    response.raise_for_status()
                    result = response.json()
                    heard = result.get("language_code") or language or "unknown"
                    return Transcription(
                        text=str(result.get("transcript", "")).strip(),
                        language=str("en-IN" if mode == "translate" else heard),
                        language_probability=1.0,
                        duration_seconds=0.0,
                        provider="sarvam-saaras-v4",
                    )
            except httpx.HTTPError:
                log.warning("Sarvam STT unavailable; falling back to local faster-whisper")
        whisper = await get_model()
        with tempfile.NamedTemporaryFile(suffix=suffix) as temp:
            temp.write(data)
            temp.flush()

            def run_transcription() -> tuple[str, str, float, float]:
                segments, info = whisper.transcribe(
                    temp.name,
                    language=(
                        language.split("-")[0] if language and language != "unknown" else None
                    ),
                    task="translate" if mode == "translate" else "transcribe",
                    vad_filter=True,
                    beam_size=1,
                    hotwords=", ".join(SPEECH_KEYTERMS) if bengaluru_location else None,
                )
                text = " ".join(segment.text.strip() for segment in segments).strip()
                return text, info.language, info.language_probability, info.duration

            text, detected_language, probability, duration = await asyncio.to_thread(
                run_transcription
            )
    except HTTPException:
        raise
    except Exception as exc:
        log.exception("Speech transcription failed")
        raise HTTPException(status_code=422, detail="Could not decode or transcribe audio") from exc
    finally:
        await audio.close()

    return Transcription(
        text=text,
        language=detected_language,
        language_probability=probability,
        duration_seconds=duration,
        provider="faster-whisper",
    )
