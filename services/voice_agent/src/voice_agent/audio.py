"""Caller audio: 8 kHz 16-bit mono PCM. Speech detection runs on stream time, not wall time.

Stream time comes from the bytes received (16 bytes = 1 ms), so the logic is deterministic in
tests and stays right even if the event loop is briefly busy.
"""

import io
import math
import struct
import wave
from array import array
from collections import deque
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
    """Cuts the caller's audio into utterances, on noisy lines too.

    Speech is audio clearly louder than the line's own background noise: `noise_rms` is the
    quietest moment of the last `noise_window_ms` (speech always has short gaps; steady
    noise doesn't), so traffic, a fan or a TV raises the bar instead of keeping an utterance
    open until `max_ms`. An utterance starts
    after `start_ms` of speech (a click or a cough doesn't count) and keeps `preroll_ms` from
    before that, so the first syllable isn't lost. It ends after `end_ms` of quiet, or at
    `max_ms`. Dips shorter than `dip_ms` (between syllables) don't break the start. While
    the agent is talking (`playing`), `barge_ms` of louder speech is needed to
    interrupt it, so a horn, a cough or the line's echo doesn't cut a question off. An
    utterance with under `min_voiced_ms` of speech in it is a blip, not speech: it is
    returned as b"" (dropped) instead of being sent to speech-to-text.
    """

    speech_rms: float = 450.0  # the floor of "loud" on a quiet line
    start_ms: float = 200.0
    end_ms: float = 900.0
    max_ms: float = 15_000.0
    preroll_ms: float = 300.0
    barge_ms: float = 400.0
    min_voiced_ms: float = 250.0
    dip_ms: float = 100.0
    above_noise: float = 3.0  # speech starts at 3x the noise level (about 10 dB)
    stay_above_noise: float = 2.0  # and continues while above 2x
    barge_boost: float = 1.5  # interrupting the agent: 1.5x louder again
    noise_window_ms: float = 1_500.0
    noise_rms: float = 1.0
    last_voiced_ms: float = 0.0  # the speech in the utterance just returned
    clock_ms: float = 0.0  # stream time: total audio received
    in_speech: bool = False
    _loud_ms: float = 0.0
    _quiet_ms: float = 0.0
    _voiced_ms: float = 0.0
    _dip_ms: float = 0.0
    _pre: bytearray = field(default_factory=bytearray)
    _buf: bytearray = field(default_factory=bytearray)
    _levels: deque[tuple[float, float]] = field(default_factory=deque)  # (ms, rms) recently

    def threshold(self, playing: bool = False) -> float:
        """How loud audio must be to start an utterance now."""
        bar = max(self.speech_rms, self.noise_rms * self.above_noise)
        return bar * self.barge_boost if playing else bar

    def _track_noise(self, rms: float, ms: float) -> None:
        self._levels.append((ms, rms))
        total = sum(m for m, _ in self._levels)
        while len(self._levels) > 1 and total - self._levels[0][0] >= self.noise_window_ms:
            total -= self._levels.popleft()[0]
        self.noise_rms = max(1.0, min(level for _, level in self._levels))

    def feed(self, chunk: bytes, playing: bool = False) -> tuple[bool, bytes | None]:
        """(speech started with this chunk, a finished utterance, b"" for a blip, or None)."""
        ms = duration_ms(chunk)
        if ms <= 0:
            return False, None
        self.clock_ms += ms
        rms = pcm_rms(chunk)
        self._track_noise(rms, ms)
        if not self.in_speech:
            self._pre.extend(chunk)
            need = self.barge_ms if playing else self.start_ms
            keep = int((self.preroll_ms + need) * BYTES_PER_MS)
            if len(self._pre) > keep:
                del self._pre[: len(self._pre) - keep]
            if rms >= self.threshold(playing):
                self._loud_ms, self._dip_ms = self._loud_ms + ms, 0.0
            else:
                self._dip_ms += ms
                if self._dip_ms >= self.dip_ms:  # a real pause, not a gap between syllables
                    self._loud_ms = 0.0
            if self._loud_ms >= need:
                self.in_speech, self._quiet_ms, self._voiced_ms = True, 0.0, self._loud_ms
                self._buf = bytearray(self._pre)
                self._pre.clear()
                return True, None
            return False, None
        self._buf.extend(chunk)
        loud = rms >= max(self.speech_rms * 0.7, self.noise_rms * self.stay_above_noise)
        if loud:
            self._quiet_ms, self._voiced_ms = 0.0, self._voiced_ms + ms
        else:
            self._quiet_ms += ms
        if self._quiet_ms >= self.end_ms or duration_ms(self._buf) >= self.max_ms:
            utterance = bytes(self._buf)
            self.in_speech, self._loud_ms = False, 0.0
            self._buf = bytearray()
            self.last_voiced_ms = self._voiced_ms
            return False, utterance if self._voiced_ms >= self.min_voiced_ms else b""
        return False, None


HUM_CUTOFF_HZ = 100.0  # mains hum and rumble sit below the voice band
TARGET_RMS = 3000.0  # a clear phone voice
MAX_GAIN = 8.0


def _high_pass(samples: list[float], rate: int) -> list[float]:
    rc = 1.0 / (2 * math.pi * HUM_CUTOFF_HZ)
    a = rc / (rc + 1.0 / rate)
    out = [0.0] * len(samples)
    prev_x, prev_y = samples[0], 0.0
    for i, x in enumerate(samples):
        prev_y = a * (prev_y + x - prev_x)
        prev_x = x
        out[i] = prev_y
    return out


def remove_hum(samples: list[float], rate: int = 8000) -> list[float]:
    """Two high-pass stages at 100 Hz: 50 Hz hum and rumble down by ~80%, voice kept."""
    if not samples:
        return []
    return _high_pass(_high_pass(samples, rate), rate)


def condition(audio: bytes, rate: int = 8000) -> bytes:
    """Ready a caller's utterance for speech-to-text: remove hum and rumble and bring a quiet
    or distant voice up to a normal level. Loud audio is never boosted, and nothing is
    pushed into clipping."""
    pcm = array("h")
    pcm.frombytes(audio[: len(audio) - len(audio) % 2])
    if not pcm:
        return b""
    out = remove_hum([float(v) for v in pcm], rate)
    # The level of the speech, not of the pauses: the loudest fifth of 20 ms frames.
    frame = rate // 50
    levels = sorted(
        (sum(v * v for v in out[i : i + frame]) / len(out[i : i + frame])) ** 0.5
        for i in range(0, len(out), frame)
    )
    speech = levels[int(len(levels) * 0.8)] if levels else 0.0
    peak = max(abs(v) for v in out)
    gain = min(MAX_GAIN, max(1.0, TARGET_RMS / speech)) if speech > 1.0 else 1.0
    if peak and peak * gain > 30_000:
        gain = 30_000 / peak
    return array("h", (max(-32768, min(32767, int(v * gain))) for v in out)).tobytes()
