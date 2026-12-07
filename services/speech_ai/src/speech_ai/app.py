"""HTTP adapter around faster-whisper. Model loading is lazy and reused."""

import asyncio
import logging
import tempfile
from pathlib import Path

from faster_whisper import WhisperModel
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from speech_ai.settings import settings

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)
app = FastAPI(title="Awaaz Setu Local Speech AI", version="0.1.0")
model: WhisperModel | None = None
model_lock = asyncio.Lock()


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
    return {"ok": True, "model_loaded": model is not None, "model": settings.model_name}


@app.post("/transcribe", response_model=Transcription)
async def transcribe(
    audio: UploadFile = File(...),
    language: str | None = Form(default=None),
) -> Transcription:
    """Transcribe an uploaded audio file; omit language for Whisper detection."""
    suffix = Path(audio.filename or "audio.wav").suffix or ".wav"
    data = await audio.read(settings.max_audio_bytes + 1)
    if not data:
        raise HTTPException(status_code=400, detail="Audio file is empty")
    if len(data) > settings.max_audio_bytes:
        raise HTTPException(status_code=413, detail="Audio file exceeds the 20 MB limit")

    try:
        whisper = await get_model()
        with tempfile.NamedTemporaryFile(suffix=suffix) as temp:
            temp.write(data)
            temp.flush()

            def run_transcription() -> tuple[str, str, float, float]:
                segments, info = whisper.transcribe(
                    temp.name,
                    language=language or None,
                    vad_filter=True,
                    beam_size=1,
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
    )
