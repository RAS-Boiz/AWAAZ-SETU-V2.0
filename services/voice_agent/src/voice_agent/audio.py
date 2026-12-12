"""Caller audio: 8 kHz 16-bit mono PCM. Speech detection runs on stream time, not wall time.

Stream time comes from the bytes received (16 bytes = 1 ms), so the logic is deterministic in
tests and stays right even if the event loop is briefly busy.
"""

import io
import struct
import wave
from array import array
from dataclasses import dataclass, field

BYTES_PER_MS = 16  # 8000 samples/s x 2 bytes


def pcm_rms(audio: bytes) -> float:
    usable = len(audio) - len(audio) % 2
    if usable == 0:
        return 0.0
    samples = struct.unpack(f"<{usable // 2}h", audio[:usable])
    return float((sum(s * s for s in samples) / len(samples)) ** 0.5)


def to_wav(audio: bytes, rate: int = 8000) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(audio[: len(audio) - len(audio) % 2])
    return out.getvalue()


def duration_ms(audio: bytes | bytearray) -> float:
    return len(audio) / BYTES_PER_MS


def at_ms(ms: float) -> int:
    """Byte offset of a stream time, on a whole sample."""
    offset = int(ms * BYTES_PER_MS)
    return offset - offset % 2


def place(track: bytearray, offset: int, audio: bytes, limit: int) -> None:
    """Writes `audio` into `track` at `offset` (silence fills any gap), up to `limit` bytes."""
    end = min(offset + len(audio), limit)
    if end <= offset:
        return
    if len(track) < end:
        track.extend(b"\x00" * (end - len(track)))
    track[offset:end] = audio[: end - offset]


def mix(caller: bytes, agent: bytes) -> bytes:
    """Both sides of the call in one mono track, so a recording can be followed like a
    conversation. Samples add up; the rare overlap that overflows is clipped."""
    a, b = array("h"), array("h")
    a.frombytes(caller[: len(caller) - len(caller) % 2])
    b.frombytes(agent[: len(agent) - len(agent) % 2])
    if len(a) < len(b):
        a, b = b, a
    out = array("h", a)
    for i, s in enumerate(b):
        if s:
            out[i] = max(-32768, min(32767, out[i] + s))
    return out.tobytes()


@dataclass
class Segmenter:
    """Cuts the caller's audio into utterances.

    An utterance starts after `start_ms` of loud audio (so a click or a cough doesn't count)
    and keeps `preroll_ms` from before that, so the first syllable isn't lost. It ends after
    `end_ms` of quiet, or at `max_ms`.
    """

    speech_rms: float = 450.0
    start_ms: float = 200.0
    end_ms: float = 900.0
    max_ms: float = 15_000.0
    preroll_ms: float = 300.0
    clock_ms: float = 0.0  # stream time: total audio received
    in_speech: bool = False
    _loud_ms: float = 0.0
    _quiet_ms: float = 0.0
    _pre: bytearray = field(default_factory=bytearray)
    _buf: bytearray = field(default_factory=bytearray)

    def feed(self, chunk: bytes) -> tuple[bool, bytes | None]:
        """(speech started with this chunk, a finished utterance or None)."""
        ms = duration_ms(chunk)
        self.clock_ms += ms
        loud = pcm_rms(chunk) >= self.speech_rms
        if not self.in_speech:
            self._pre.extend(chunk)
            keep = int((self.preroll_ms + self.start_ms) * BYTES_PER_MS)
            if len(self._pre) > keep:
                del self._pre[: len(self._pre) - keep]
            self._loud_ms = self._loud_ms + ms if loud else 0.0
            if self._loud_ms >= self.start_ms:
                self.in_speech, self._quiet_ms = True, 0.0
                self._buf = bytearray(self._pre)
                self._pre.clear()
                return True, None
            return False, None
        self._buf.extend(chunk)
        self._quiet_ms = self._quiet_ms + ms if not loud else 0.0
        if self._quiet_ms >= self.end_ms or duration_ms(self._buf) >= self.max_ms:
            utterance = bytes(self._buf)
            self.in_speech, self._loud_ms = False, 0.0
            self._buf = bytearray()
            return False, utterance
        return False, None
