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

from voice_agent import app as agent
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
    running_voice_agent, mock_core_api, fake_transcribe
):
    fake_transcribe.append("There is a big pothole near the bus stop")
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=s1&mode=intake"
    await _intake_call(url, digit="1")
    await _wait_for(mock_core_api)
    assert len(mock_core_api) == 1
    req = mock_core_api[0]
    assert req.url.path == "/complaints"
    assert req.headers["Idempotency-Key"] == "s1-final"
    body = json.loads(req.content)
    assert body["session_id"] == "s1" and body["category"] == "pothole"
    assert "pothole near the bus stop" in body["transcript"]


async def test_cancelled_intake_files_nothing(running_voice_agent, mock_core_api, fake_transcribe):
    fake_transcribe.append("There is a big pothole near the bus stop")
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=s2&mode=intake"
    await _intake_call(url, digit="2")
    await _wait_for(mock_core_api, timeout=0.5)
    assert mock_core_api == []


async def test_greeting_chunks_are_20ms_aligned():
    assert agent.CHUNK % 320 == 0
    assert len(agent.GREETING) % 2 == 0  # whole 16-bit samples
