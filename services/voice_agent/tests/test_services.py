"""The HTTP calls the agent makes: auth headers, idempotency, retries and the speech cache."""

import json

import httpx
import pytest

from awaaz_contracts.models import CreateComplaint
from voice_agent import services
from voice_agent.settings import settings

CREATED = {
    "complaint_id": "00000000-0000-0000-0000-000000000001",
    "ticket_id": "00000000-0000-0000-0000-000000000002",
    "ticket_number": "AS-1001",
}


@pytest.fixture
def core(monkeypatch):
    calls: list[httpx.Request] = []
    replies: list[httpx.Response] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return replies.pop(0) if replies else httpx.Response(200, json=CREATED)

    monkeypatch.setattr(services, "core_api_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(settings, "core_api_service_token", "svc")
    return calls, replies


async def test_filing_uses_the_service_token_and_a_per_call_key(core):
    calls, _ = core
    body = CreateComplaint(session_id="s1", caller_phone="+91", landmark_id=9, needs_review=False)
    created = await services.create_complaint(body)
    assert created.ticket_number == "AS-1001"
    (req,) = calls
    assert req.url.path == "/complaints"
    assert req.headers["Idempotency-Key"] == "s1-submit"
    assert req.headers["Authorization"] == "Bearer svc"
    assert json.loads(req.content)["landmark_id"] == 9


async def test_filing_retries_a_server_error_with_the_same_key(core):
    calls, replies = core
    replies.append(httpx.Response(503))
    await services.create_complaint(CreateComplaint(session_id="s2", caller_phone="+91"))
    assert [r.headers["Idempotency-Key"] for r in calls] == ["s2-submit", "s2-submit"]


async def test_filing_does_not_retry_a_refusal(core):
    calls, replies = core
    replies.append(httpx.Response(401))
    with pytest.raises(httpx.HTTPStatusError):
        await services.create_complaint(CreateComplaint(session_id="s3", caller_phone="+91"))
    assert len(calls) == 1


async def test_understand_resolve_and_upload(core):
    calls, replies = core
    replies.append(
        httpx.Response(
            200,
            json={
                "category": "pothole",
                "injury": None,
                "emergency": False,
                "landmark_text": "sony world",
                "summary_en": "Pothole",
                "confidence": 0.9,
                "method": "keywords",
                "missing_fields": ["injury"],
            },
        )
    )
    replies.append(httpx.Response(200, json={"matches": []}))
    replies.append(httpx.Response(204))
    result = await services.understand("gaddha", {"category": None})
    assert result.category == "pothole"
    assert (await services.resolve("sony world")).matches == []
    await services.upload_recording("s4", b"\x00" * 3200)
    assert [r.url.path for r in calls] == ["/understand", "/geo/resolve", "/recordings/s4"]
    assert json.loads(calls[0].content)["lang"] == "hi-IN"
    assert calls[2].method == "PUT" and calls[2].content[:4] == b"RIFF"
    assert all(r.headers["Authorization"] == "Bearer svc" for r in calls)


async def test_speech_calls_and_cache(monkeypatch):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/transcribe":
            return httpx.Response(200, json={"text": " गड्ढा है "})
        return httpx.Response(200, content=b"\x01\x02" * 800 + b"\x03")  # odd byte dropped

    monkeypatch.setattr(services, "speech_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(settings, "speech_team_token", "team")
    services._TTS_CACHE.clear()
    assert await services.transcribe(b"\x00" * 3200) == "गड्ढा है"
    assert b'name="language"\r\n\r\nhi-IN' in calls[0].content
    first = await services.speak("नमस्ते")
    again = await services.speak("नमस्ते")
    assert first == again and len(first) == 1600
    assert [r.url.path for r in calls] == ["/transcribe", "/speak/pcm"]  # cached the second time
    assert all(r.headers["Authorization"] == "Bearer team" for r in calls)


async def test_callback_request_retries_a_server_error(core):
    from awaaz_contracts.models import CallbackReason

    calls, replies = core
    replies += [httpx.Response(502), httpx.Response(201)]
    await services.request_callback("s9", "unknown", CallbackReason.SILENCE, "")
    assert [r.url.path for r in calls] == ["/callbacks", "/callbacks"]
    assert json.loads(calls[0].content) == {
        "session_id": "s9",
        "caller_phone": "unknown",
        "reason": "silence",
        "transcript": "",
    }
    assert calls[0].headers["Authorization"] == "Bearer svc"


async def test_session_is_saved_with_a_ttl(monkeypatch):
    saved: dict[str, tuple[str, int]] = {}

    class FakeRedis:
        async def set(self, key: str, value: str, ex: int) -> None:
            saved[key] = (value, ex)

    monkeypatch.setattr(services, "_session_store", lambda: FakeRedis())
    await services.save_session("s1", {"stage": "confirm", "draft": {"category": "water"}})
    value, ttl = saved["session:s1"]
    assert json.loads(value)["stage"] == "confirm" and ttl == 3600


async def test_session_save_never_breaks_a_call(monkeypatch):
    class DownRedis:
        async def set(self, *a, **kw) -> None:
            raise ConnectionError("redis down")

    monkeypatch.setattr(services, "_session_store", lambda: DownRedis())
    await services.save_session("s1", {})  # logged, not raised
    monkeypatch.setattr(settings, "redis_url", "")
    monkeypatch.undo()
    assert services._session_store() is None  # no REDIS_URL in tests: nothing saved
