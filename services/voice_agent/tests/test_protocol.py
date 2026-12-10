import asyncio
import base64
import json
import socket
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import uvicorn
import websockets

from awaaz_contracts.models import TelephonyProvider
from voice_agent import app as agent
from voice_agent import fake_vobiz
from voice_agent.fake_exotel import fake_call


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def mock_core_api(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "complaint_id": "00000000-0000-0000-0000-000000000001",
                "ticket_id": "00000000-0000-0000-0000-000000000002",
                "ticket_number": "AS-1001",
            },
        )

    monkeypatch.setattr(agent, "core_api_transport", httpx.MockTransport(handler))
    return calls


@pytest.fixture
async def running_voice_agent() -> AsyncIterator[int]:
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(agent.app, host="127.0.0.1", port=port, log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    yield port
    server.should_exit = True
    await task


async def _wait_for(calls: list[httpx.Request], n: int = 1, timeout: float = 3.0) -> None:
    for _ in range(int(timeout / 0.05)):
        if len(calls) >= n:
            return
        await asyncio.sleep(0.05)


@pytest.fixture
def fake_transcribe(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stub the speech_ai call; append text to the returned list to script what it hears."""
    replies: list[str] = []

    async def transcribe(audio: bytes) -> str:
        return replies.pop(0) if replies else ""

    monkeypatch.setattr(agent, "transcribe", transcribe)
    return replies


@pytest.fixture
def played(monkeypatch: pytest.MonkeyPatch) -> list[bytes]:
    """Records every prompt the agent plays to the caller (and still sends it)."""
    clips: list[bytes] = []
    original = agent.play

    async def record(ws: Any, stream_sid: Any, audio: bytes, provider: Any = None) -> None:
        clips.append(audio)
        await original(ws, stream_sid, audio, provider or TelephonyProvider.EXOTEL)

    monkeypatch.setattr(agent, "play", record)
    return clips


async def _intake_call(url: str, digit: str) -> None:
    """Start a call, speak one utterance (followed by silence), press `digit`, hang up."""
    async with websockets.connect(url) as ws:
        reader = asyncio.create_task(_drain(ws))
        await ws.send(json.dumps({"event": "connected"}))
        await ws.send(
            json.dumps(
                {
                    "event": "start",
                    "stream_sid": "st_1",
                    "start": {"stream_sid": "st_1", "call_sid": "CA_test", "from": "+9198xxxxxx"},
                }
            )
        )
        # 6 x 200 ms of quiet audio: enough bytes and silence to close one utterance.
        quiet = base64.b64encode(b"\x00" * 3200).decode()
        for _ in range(6):
            await ws.send(json.dumps({"event": "media", "media": {"payload": quiet}}))
        await ws.send(json.dumps({"event": "dtmf", "dtmf": {"digit": digit}}))
        await ws.send(json.dumps({"event": "stop"}))
        await ws.wait_closed()
        reader.cancel()


async def _drain(ws: Any) -> None:
    async for _ in ws:
        pass


async def test_fake_call_gets_greeting(running_voice_agent, mock_core_api, fake_transcribe):
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=s1&mode=intake"
    assert await fake_call(url) > 0
    await _wait_for(mock_core_api, timeout=0.5)
    assert mock_core_api == []  # silence alone never files a ticket


async def test_confirmed_intake_files_one_complaint(
    running_voice_agent, mock_core_api, fake_transcribe, played, monkeypatch
):
    monkeypatch.setattr(agent.settings, "core_api_service_token", "svc-token")
    fake_transcribe.append("There is a big pothole near the bus stop")
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=s1&mode=intake"
    await _intake_call(url, digit="1")
    await _wait_for(mock_core_api)
    assert len(mock_core_api) == 1
    req = mock_core_api[0]
    assert req.url.path == "/complaints"
    assert req.headers["Idempotency-Key"] == "s1-final"
    assert req.headers["Authorization"] == "Bearer svc-token"
    body = json.loads(req.content)
    assert body["session_id"] == "s1" and body["category"] == "pothole"
    assert "pothole near the bus stop" in body["transcript"]
    # The caller is told how to confirm, then hears that the ticket was registered.
    assert played == [agent.GREETING, agent.CONFIRM_PROMPT, agent.FILED_PROMPT]


async def test_cancelled_intake_files_nothing(
    running_voice_agent, mock_core_api, fake_transcribe, played
):
    fake_transcribe.append("There is a big pothole near the bus stop")
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=s2&mode=intake"
    await _intake_call(url, digit="2")
    await _wait_for(mock_core_api, timeout=0.5)
    assert mock_core_api == []
    assert played == [agent.GREETING, agent.CONFIRM_PROMPT, agent.CANCELLED_PROMPT]


async def test_keypad_before_speaking_plays_no_prompt(
    running_voice_agent, mock_core_api, fake_transcribe, played
):
    # Nothing was recognised, so 1 or 2 has nothing to confirm or cancel.
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=s3&mode=intake"
    await _intake_call(url, digit="2")
    await _wait_for(mock_core_api, timeout=0.5)
    assert mock_core_api == []
    assert played == [agent.GREETING]


def test_prompts_are_whole_samples():
    for clip in (agent.WELCOME, agent.CONFIRM_PROMPT, agent.FILED_PROMPT, agent.CANCELLED_PROMPT):
        assert len(clip) > 16000 and len(clip) % 2 == 0  # > 1 s of 16-bit audio


async def test_greeting_chunks_are_20ms_aligned():
    assert agent.CHUNK % 320 == 0
    assert agent.CHUNK >= 3200  # Exotel's minimum chunk size
    assert len(agent.GREETING) % 2 == 0  # whole 16-bit samples


@pytest.mark.parametrize("n", [0, 1, 999, 3200, 3201, 20160])
def test_pad_to_chunk_makes_every_chunk_full(n):
    padded = agent.pad_to_chunk(b"\x01" * n)
    assert len(padded) % agent.CHUNK == 0
    assert padded[:n] == b"\x01" * n and set(padded[n:]) <= {0}


async def test_fake_vobiz_call_gets_greeting(running_voice_agent, mock_core_api, fake_transcribe):
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=v1&mode=intake&provider=vobiz"
    assert await fake_vobiz.fake_call(url) > 0
    await _wait_for(mock_core_api, timeout=0.5)
    assert mock_core_api == []  # silence alone never files a ticket, on Vobiz either


async def test_confirmed_vobiz_intake_files_one_complaint(
    running_voice_agent, mock_core_api, fake_transcribe, played
):
    """Vobiz: 20 ms frames, camelCase IDs, no stop event (the socket just closes)."""
    fake_transcribe.append("There is a big pothole near the bus stop")
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=v2&mode=intake&provider=vobiz"
    async with websockets.connect(url) as ws:
        reader = asyncio.create_task(_drain(ws))
        start = {"callId": "call_test", "streamId": "stream_test"}
        await ws.send(json.dumps({"event": "start", "start": start}))
        quiet = base64.b64encode(b"\x00" * 320).decode()
        for _ in range(60):  # 1.2 s of 20 ms silence: closes one utterance
            media = {"track": "inbound", "payload": quiet}
            await ws.send(json.dumps({"event": "media", "streamId": "stream_test", "media": media}))
        await ws.send(json.dumps({"event": "dtmf", "dtmf": {"digit": "1"}}))
        await _wait_for(mock_core_api)
        reader.cancel()
    assert len(mock_core_api) == 1
    assert mock_core_api[0].headers["Idempotency-Key"] == "v2-final"
    assert json.loads(mock_core_api[0].content)["category"] == "pothole"
    assert played[:2] == [agent.GREETING, agent.CONFIRM_PROMPT]


def test_vobiz_play_audio_message_shape():
    msg = json.loads(agent.media_message("st", b"\x00" * 960, TelephonyProvider.VOBIZ))
    assert msg["event"] == "playAudio" and msg["streamId"] == "st"
    assert msg["media"]["contentType"] == "audio/x-l16" and msg["media"]["sampleRate"] == 8000


def test_vobiz_chunks_are_20ms_aligned_and_at_most_60ms():
    assert agent.VOBIZ_CHUNK % 320 == 0 and agent.VOBIZ_CHUNK <= 960


def test_parse_start_per_provider():
    exotel = {"event": "start", "stream_sid": "s", "start": {"call_sid": "c", "from": "+91"}}
    assert agent.parse_start(exotel, TelephonyProvider.EXOTEL) == ("s", "c", "+91")
    vobiz = {"event": "start", "start": {"streamId": "s", "callId": "c"}}
    assert agent.parse_start(vobiz, TelephonyProvider.VOBIZ) == ("s", "c", None)
