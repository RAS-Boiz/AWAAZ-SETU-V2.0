import asyncio
import json
import socket
from collections.abc import AsyncIterator

import httpx
import pytest
import uvicorn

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


async def test_fake_call_gets_greeting(running_voice_agent, mock_core_api):
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=s1&mode=intake"
    assert await fake_call(url) > 0
    await _wait_for(mock_core_api)
    assert len(mock_core_api) == 1
    req = mock_core_api[0]
    assert req.url.path == "/complaints"
    assert req.headers["Idempotency-Key"] == "s1-final"
    body = json.loads(req.content)
    assert body["session_id"] == "s1" and body["category"] == "pothole"


async def test_greeting_chunks_are_20ms_aligned():
    assert agent.CHUNK % 320 == 0
    assert agent.CHUNK >= 3200  # Exotel's minimum chunk size
    assert len(agent.GREETING) % 2 == 0  # whole 16-bit samples


@pytest.mark.parametrize("n", [0, 1, 999, 3200, 3201, 20160])
def test_pad_to_chunk_makes_every_chunk_full(n):
    padded = agent.pad_to_chunk(b"\x01" * n)
    assert len(padded) % agent.CHUNK == 0
    assert padded[:n] == b"\x01" * n and set(padded[n:]) <= {0}


async def test_fake_vobiz_call_gets_greeting(running_voice_agent, mock_core_api):
    url = f"ws://127.0.0.1:{running_voice_agent}/ws?session=v1&mode=intake&provider=vobiz"
    assert await fake_vobiz.fake_call(url) > 0
    # Vobiz has no stop event: closing the socket must still file the complaint, once.
    await _wait_for(mock_core_api)
    assert len(mock_core_api) == 1
    assert mock_core_api[0].headers["Idempotency-Key"] == "v1-final"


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
