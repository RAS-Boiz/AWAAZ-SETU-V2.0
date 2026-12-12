"""Swappable boundaries for capabilities supplied by external services.

Implementations belong in the service that owns the integration; contracts must
not import a vendor SDK or perform network calls.
"""

from collections.abc import AsyncIterator
from typing import Protocol

from pydantic import BaseModel


class Transcript(BaseModel):
    text: str
    language: str
    is_final: bool = True


class SpeechToText(Protocol):
    async def transcribe(self, audio: bytes, language: str | None = None) -> Transcript: ...

    async def stream(
        self, audio: AsyncIterator[bytes], language: str | None = None
    ) -> AsyncIterator[Transcript]: ...


class TextToSpeech(Protocol):
    async def synthesize(self, text: str, language: str) -> bytes: ...


class LLMProvider(Protocol):
    async def complete(self, prompt: str, *, purpose: str) -> str: ...


class Telephony(Protocol):
    async def start_call(self, phone_number: str, callback_url: str) -> str: ...


class Messaging(Protocol):
    async def send(self, phone_number: str, message: str, *, language: str) -> str: ...


class GovernmentPortal(Protocol):
    async def create_draft(self, complaint_id: str, content: str) -> str: ...


class GeocodedPoint(BaseModel):
    lat: float
    lng: float
    accuracy_m: float | None = None
    confidence: float | None = None


class Geocoder(Protocol):
    async def geocode(self, place_text: str) -> GeocodedPoint | None: ...
