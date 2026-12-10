"""A fake Vobiz client: plays one call using Vobiz's stream protocol, as documented.

Usage:  uv run python -m voice_agent.fake_vobiz "ws://localhost:8100/ws?session=s1&provider=vobiz"
"""

import asyncio
import base64
import json
import sys

import websockets


async def fake_call(url: str, media_frames: int = 10) -> int:
    """Plays one call against `url`. Returns how many `playAudio` messages the agent sent back."""
    received = 0
    async with websockets.connect(url) as ws:
        await ws.send(
            json.dumps(
                {
                    "sequenceNumber": 0,
                    "event": "start",
                    "start": {
                        "callId": "call_test",
                        "streamId": "stream_test",
                        "accountId": "1",
                        "tracks": ["inbound"],
                        "mediaFormat": {"encoding": "audio/x-l16", "sampleRate": 8000},
                    },
                    "extra_headers": "{}",
                }
            )
        )
        silence = base64.b64encode(b"\x00" * 320).decode()  # 20 ms frames, like Vobiz
        for i in range(media_frames):
            await ws.send(
                json.dumps(
                    {
                        "sequenceNumber": i + 1,
                        "streamId": "stream_test",
                        "event": "media",
                        "media": {"track": "inbound", "chunk": i + 1, "payload": silence},
                    }
                )
            )
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 0.3))
                received += msg.get("event") == "playAudio" and msg.get("streamId") == "stream_test"
            except TimeoutError:
                pass
    # No stop event: Vobiz ends the stream by closing the socket.
    return received


if __name__ == "__main__":
    target = (
        sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8100/ws?session=fake1&provider=vobiz"
    )
    n = asyncio.run(fake_call(target))
    print(f"received {n} playAudio message(s) from the agent")
    sys.exit(0 if n > 0 else 1)
