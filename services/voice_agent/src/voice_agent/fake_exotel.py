"""A fake Exotel client, so KYC doesn't block development.

Usage:  uv run python -m voice_agent.fake_exotel "ws://localhost:8100/ws?session=s1&mode=intake"
"""

import asyncio
import base64
import json
import sys

import websockets


async def fake_call(url: str, media_frames: int = 10) -> int:
    """Plays one call against `url`. Returns how many `media` messages the agent sent back."""
    received = 0
    async with websockets.connect(url) as ws:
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
        silence = base64.b64encode(b"\x00" * 3200).decode()
        for _ in range(media_frames):
            await ws.send(json.dumps({"event": "media", "media": {"payload": silence}}))
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 0.3))
                received += msg.get("event") == "media"
            except TimeoutError:
                pass
        await ws.send(json.dumps({"event": "stop"}))
    return received


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8100/ws?session=fake1"
    n = asyncio.run(fake_call(target))
    print(f"received {n} media message(s) from the agent")
    sys.exit(0 if n > 0 else 1)
