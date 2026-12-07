"""Writes a placeholder greeting (a soft three-note chime) as raw 8 kHz 16-bit mono PCM.

Replace it with a real recorded greeting when you have one:

    ffmpeg -i greeting.mp3 -ar 8000 -ac 1 -f s16le \
        services/voice_agent/src/voice_agent/assets/greeting.raw
"""

import math
import struct
import sys
from pathlib import Path

RATE = 8000
OUT = Path(__file__).resolve().parents[1] / "src" / "voice_agent" / "assets" / "greeting.raw"


def tone(freq: float, seconds: float, volume: float = 0.35) -> bytes:
    n = int(RATE * seconds)
    fade = int(RATE * 0.02)
    samples = []
    for i in range(n):
        env = min(1.0, i / fade, (n - i) / fade)
        samples.append(int(32767 * volume * env * math.sin(2 * math.pi * freq * i / RATE)))
    return struct.pack(f"<{n}h", *samples)


def main() -> None:
    gap = b"\x00\x00" * int(RATE * 0.08)
    audio = tone(523.25, 0.3) + gap + tone(659.25, 0.3) + gap + tone(783.99, 0.5)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(audio)
    print(f"wrote {OUT} ({len(audio)} bytes, {len(audio) / (RATE * 2):.2f}s)", file=sys.stderr)


if __name__ == "__main__":
    main()
