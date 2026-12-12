import struct

from voice_agent.audio import BYTES_PER_MS, Segmenter, at_ms, mix, pcm_rms, place, to_wav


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


def test_long_speech_is_cut_at_the_limit():
    seg = Segmenter(max_ms=2000)
    utterances = [u for _, u in feed(seg, tone(5000)) if u]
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
