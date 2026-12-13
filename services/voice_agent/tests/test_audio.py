import math
import random
import struct

from voice_agent.audio import (
    BYTES_PER_MS,
    Segmenter,
    at_ms,
    condition,
    mix,
    pcm_rms,
    place,
    remove_hum,
    to_wav,
)


def tone(ms: int, level: int = 3000) -> bytes:
    n = ms * BYTES_PER_MS // 2
    return struct.pack(f"<{n}h", *([level, -level] * (n // 2)))


def quiet(ms: int) -> bytes:
    return b"\x00" * (ms * BYTES_PER_MS)


def feed(seg: Segmenter, audio: bytes, step_ms: int = 20) -> list[tuple[bool, bytes | None]]:
    step = step_ms * BYTES_PER_MS
    return [seg.feed(audio[i : i + step]) for i in range(0, len(audio), step)]


def test_rms_and_wav():
    assert pcm_rms(b"") == 0.0 and pcm_rms(tone(20)) == 3000.0
    assert to_wav(quiet(10))[:4] == b"RIFF"


def test_silence_is_never_an_utterance():
    seg = Segmenter()
    assert all(r == (False, None) for r in feed(seg, quiet(5000)))
    assert seg.clock_ms == 5000


def test_a_click_does_not_start_speech():
    seg = Segmenter(start_ms=200)
    assert all(not started for started, _ in feed(seg, tone(100) + quiet(1000)))


def test_utterance_keeps_the_lead_in_and_ends_on_quiet():
    seg = Segmenter(start_ms=200, end_ms=900, preroll_ms=300)
    results = feed(seg, quiet(1000) + tone(600) + quiet(1000))
    started = [i for i, (s, _) in enumerate(results) if s]
    assert started == [(1000 + 200) // 20 - 1]  # after 200 ms of speech
    utterances = [u for _, u in results if u]
    assert len(utterances) == 1
    # 300 ms lead-in + 600 ms speech + 900 ms of quiet that ended it
    assert len(utterances[0]) == (300 + 600 + 900) * BYTES_PER_MS
    assert not seg.in_speech


def speech(ms: int, level: int = 3000) -> bytes:
    """Speech-like: syllables with the short dips between them that real speech has."""
    out = b""
    while len(out) < ms * BYTES_PER_MS:
        out += tone(160, level) + tone(40, level // 10)
    return out[: ms * BYTES_PER_MS]


def noise(ms: int, rms: float, seed: int = 7) -> bytes:
    """Steady background noise (traffic, a fan) at about this level."""
    rng = random.Random(seed)
    n = ms * BYTES_PER_MS // 2
    return struct.pack(
        f"<{n}h", *(max(-32768, min(32767, int(rng.gauss(0, rms)))) for _ in range(n))
    )


def hum(ms: int, level: int = 4000, hz: int = 50) -> bytes:
    n = ms * BYTES_PER_MS // 2
    return struct.pack(
        f"<{n}h", *(int(level * math.sin(2 * math.pi * hz * i / 8000)) for i in range(n))
    )


def add(a: bytes, b: bytes) -> bytes:
    """Two sounds at once."""
    x, y = struct.unpack(f"<{len(a) // 2}h", a), struct.unpack(f"<{len(b) // 2}h", b)
    return struct.pack(
        f"<{len(x)}h", *(max(-32768, min(32767, p + q)) for p, q in zip(x, y, strict=True))
    )


def test_long_speech_is_cut_at_the_limit():
    seg = Segmenter(max_ms=2000)
    utterances = [u for _, u in feed(seg, speech(5000)) if u]
    assert len(utterances) == 2 and all(len(u) <= 2000 * BYTES_PER_MS + 400 for u in utterances)


def pcm(*samples: int) -> bytes:
    return struct.pack(f"<{len(samples)}h", *samples)


def test_mix_puts_both_sides_in_one_track_and_clips_overflow():
    caller = pcm(100, -100, 0, 30000)
    agent = pcm(1, 1, 5, 10000, 7)  # longer: the goodbye went on after the caller stopped
    assert mix(caller, agent) == pcm(101, -99, 5, 32767, 7)
    assert mix(b"", agent) == agent
    assert mix(caller, b"") == caller


def test_place_writes_at_stream_time_and_respects_the_limit():
    track = bytearray()
    place(track, at_ms(1), pcm(9, 9), limit=1000)  # 1 ms in = byte 16
    assert len(track) == 20 and track[16:] == pcm(9, 9) and not any(track[:16])
    place(track, 18, pcm(5, 5, 5), limit=22)  # cut at the limit
    assert track[16:] == pcm(9, 5, 5)
    place(track, 30, pcm(1), limit=22)  # past the limit: ignored
    assert len(track) == 22
    assert at_ms(0.03) == 0 and at_ms(1.5) == 24  # always on a whole sample


# ---------------------------------------------------------------- noisy lines
def test_steady_street_noise_is_never_an_utterance():
    seg = Segmenter()
    results = feed(seg, noise(6000, 1500))  # far above the quiet-line bar of 450
    assert not any(started for started, _ in results)
    assert 900 < seg.noise_rms < 1500  # it learned the line's level


def test_speech_over_street_noise_starts_and_ends_on_time():
    """Before: noise above the fixed bar kept an utterance open until the 25 s limit."""
    seg = Segmenter(end_ms=900, max_ms=25_000)
    street = noise(2000, 1500)
    call = street + add(speech(1200, 6000), noise(1200, 1500, seed=8)) + noise(2000, 1500, seed=9)
    results = feed(seg, call)
    utterances = [u for _, u in results if u is not None]
    assert len(utterances) == 1 and utterances[0]
    assert len(utterances[0]) < 3000 * BYTES_PER_MS  # the speech, not the whole call


def test_a_quiet_caller_on_a_quiet_line_is_heard():
    seg = Segmenter()
    results = feed(seg, quiet(1000) + speech(1000, 900) + quiet(1500))
    assert [u for _, u in results if u]


def test_a_horn_does_not_interrupt_the_agent_but_speech_does():
    seg = Segmenter(barge_ms=400)
    results = [seg.feed(c, playing=True) for c in chunks(quiet(500) + tone(300, 8000) + quiet(500))]
    assert not any(started for started, _ in results)  # 0.3 s horn
    results = [seg.feed(c, playing=True) for c in chunks(speech(800))]
    assert any(started for started, _ in results)


def test_a_blip_is_dropped_not_sent_to_speech_to_text():
    seg = Segmenter(start_ms=200, min_voiced_ms=250, end_ms=900)
    results = feed(seg, quiet(500) + tone(220) + quiet(1200))  # a door: 0.22 s
    assert [u for _, u in results if u is not None] == [b""]
    results = feed(seg, speech(600) + quiet(1200))  # "haan": kept
    assert [u for _, u in results if u] and seg.last_voiced_ms >= 250


def test_condition_removes_hum_and_brings_up_a_quiet_voice():
    voice = speech(1000, 400)  # a quiet, distant caller
    cleaned = condition(add(voice, hum(1000, 2000)))
    assert len(cleaned) == len(voice)
    assert pcm_rms(cleaned) > 4 * pcm_rms(voice) * 0.8  # brought up


def test_hum_is_removed_and_the_voice_band_kept():
    def level(samples: list[float]) -> float:
        tail = samples[2000:]  # after the filter settles
        return (sum(v * v for v in tail) / len(tail)) ** 0.5

    def sine(hz: int) -> list[float]:
        return [3000 * math.sin(2 * math.pi * hz * i / 8000) for i in range(8000)]

    def kept(hz: int) -> float:
        return level(remove_hum(sine(hz))) / level(sine(hz))

    # Relative to the middle of the voice band (the overall level is set afterwards).
    assert kept(50) < 0.25 * kept(1000)  # mains hum
    assert kept(300) > 0.85 * kept(1000)  # the bottom of the phone band
    assert kept(3000) > 0.95 * kept(1000)


def test_condition_never_boosts_loud_audio_into_clipping():
    loud = speech(500, 20000)
    cleaned = condition(loud)
    samples = struct.unpack(f"<{len(cleaned) // 2}h", cleaned)
    assert max(abs(v) for v in samples) <= 30_000
    assert condition(b"") == b""


def chunks(audio: bytes, step_ms: int = 20) -> list[bytes]:
    step = step_ms * BYTES_PER_MS
    return [audio[i : i + step] for i in range(0, len(audio), step)]
