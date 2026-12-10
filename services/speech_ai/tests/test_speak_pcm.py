"""/speak/pcm: Bulbul speech as raw phone audio (Sarvam is mocked)."""

import base64
import io
import json
import wave

import httpx
import pytest
from fastapi.testclient import TestClient
from speech_ai import app as speech


def wav(rate: int = 8000, frames: bytes = b"\x01\x02" * 400) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)
    return out.getvalue()


@pytest.fixture
def sarvam(monkeypatch):
    calls: list[httpx.Request] = []
    replies: list[httpx.Response] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return replies.pop(0)

    monkeypatch.setattr(speech, "sarvam_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(speech.settings, "sarvam_api_key", "key")
    monkeypatch.setattr(speech.settings, "speech_team_token", "")
    return calls, replies


def test_returns_raw_8khz_pcm(sarvam):
    calls, replies = sarvam
    replies.append(httpx.Response(200, json={"audios": [base64.b64encode(wav()).decode()]}))
    r = TestClient(speech.app).post("/speak/pcm", json={"text": "नमस्ते", "language": "hi-IN"})
    assert r.status_code == 200
    assert r.content == b"\x01\x02" * 400  # no WAV header: ready to stream to a phone
    assert r.headers["content-type"].startswith("audio/L16;rate=8000")
    sent = json.loads(calls[0].content)
    assert calls[0].url.path == "/text-to-speech"
    assert sent["speech_sample_rate"] == 8000 and sent["target_language_code"] == "hi-IN"
    assert calls[0].headers["api-subscription-key"] == "key"


def test_wrong_sample_rate_is_refused(sarvam):
    _, replies = sarvam
    replies.append(httpx.Response(200, json={"audios": [base64.b64encode(wav(22050)).decode()]}))
    r = TestClient(speech.app).post("/speak/pcm", json={"text": "x"})
    assert r.status_code == 502


def test_sarvam_error_is_a_502(sarvam):
    _, replies = sarvam
    replies.append(httpx.Response(429, json={"error": "rate limited"}))
    assert TestClient(speech.app).post("/speak/pcm", json={"text": "x"}).status_code == 502


def test_without_a_key_it_says_so(monkeypatch):
    monkeypatch.setattr(speech.settings, "sarvam_api_key", "")
    assert TestClient(speech.app).post("/speak/pcm", json={"text": "x"}).status_code == 503
