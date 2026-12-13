"""Whole calls over a real WebSocket, for both providers, with the HTTP services stubbed."""

import asyncio
import base64
import json
import socket
import struct
from collections.abc import AsyncIterator
from typing import Any

import pytest
import uvicorn
import websockets

from awaaz_contracts.models import (
    CallbackReason,
    Category,
    ComplaintCreated,
    CreateComplaint,
    GeoResolveResult,
    LandmarkMatch,
    TelephonyProvider,
    UnderstandResult,
    VerifyContext,
    VerifyResponse,
)
from voice_agent import app as agent
from voice_agent import fake_vobiz, services
from voice_agent.dialogue import P, callback_text
from voice_agent.fake_exotel import fake_call
from voice_agent.lang import (
    EN,
    hold_text,
    line_check_text,
    place_clarify_prompt,
    unclear_text,
)

SONY = LandmarkMatch(
    landmark_id=9, name="Sony World Signal", ward_id="w", lat=12.93, lng=77.62, score=97
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
async def server() -> AsyncIterator[int]:
    port = _free_port()
    srv = uvicorn.Server(
        uvicorn.Config(agent.app, host="127.0.0.1", port=port, log_level="warning")
    )
    task = asyncio.create_task(srv.serve())
    while not srv.started:
        await asyncio.sleep(0.05)
    yield port
    srv.should_exit = True
    await task


class Fakes:
    """Scripted speech_ai and Core API."""

    def __init__(self) -> None:
        self.heard: list[str] = []  # what speech-to-text returns, in order
        self.understood: list[UnderstandResult] = []
        self.places: list[list[LandmarkMatch]] = []
        self.spoken: list[str] = []  # every text the agent synthesised
        self.filed: list[CreateComplaint] = []
        self.uploads: list[tuple[str, bytes]] = []
        self.callbacks: list[tuple[str, CallbackReason]] = []
        self.sessions: list[dict[str, Any]] = []  # every Redis snapshot
        self.tts_ms = 200  # length of every synthesised clip
        self.tts_down = False
        self.understand_delay_s = 0.0
        self.understand_failures = 0  # how many /understand calls fail first
        self.verify_answers: list[tuple[str, VerifyResponse, str]] = []
        self.spoken_langs: list[str] = []  # the language of each synthesised text
        self.stt_langs: list[str] = []  # the language each utterance was transcribed in
        self.detected = ""  # the language speech-to-text hears at the language menu


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> Fakes:
    f = Fakes()

    async def transcribe(audio: bytes, lang: str = "hi-IN") -> str:
        f.stt_langs.append(lang)
        return f.heard.pop(0) if f.heard else ""

    async def detect_language(audio: bytes) -> tuple[str, str]:
        return (f.heard.pop(0) if f.heard else ""), f.detected

    async def speak(text: str, lang: str = "hi-IN") -> bytes:
        f.spoken.append(text)
        f.spoken_langs.append(lang)
        if f.tts_down:
            raise RuntimeError("speech_ai down")
        return b"\x01\x00" * (f.tts_ms * 8)

    async def understand(
        text: str, collected: dict[str, object], lang: str = "hi-IN"
    ) -> UnderstandResult:
        await asyncio.sleep(f.understand_delay_s)
        if f.understand_failures:
            f.understand_failures -= 1
            raise RuntimeError("core_api down")
        return f.understood.pop(0)

    async def resolve(
        text: str, precise: bool = False, near: LandmarkMatch | None = None
    ) -> GeoResolveResult:
        return GeoResolveResult(matches=f.places.pop(0) if f.places else [])

    async def create_complaint(body: CreateComplaint) -> ComplaintCreated:
        f.filed.append(body)
        return ComplaintCreated(
            complaint_id="00000000-0000-0000-0000-000000000001",
            ticket_id="00000000-0000-0000-0000-000000000002",
            ticket_number="AS-1005",
        )

    async def upload_recording(session: str, audio: bytes) -> None:
        f.uploads.append((session, audio))

    async def request_callback(
        session: str, caller: str, reason: CallbackReason, transcript: str
    ) -> None:
        f.callbacks.append((session, reason))

    async def save_session(session: str, state: dict[str, Any]) -> None:
        f.sessions.append({"session": session, **state})

    async def verify_context(session: str) -> VerifyContext:
        return VerifyContext(
            notification_id="00000000-0000-0000-0000-0000000000aa",
            ticket_number="AS-1012",
            department="Roads",
            lang="hi-IN",
            intro="टिकट {ticket}, {department} ने हल कर दी है।",
            question="क्या यह ठीक हो गई है? हाँ के लिए 1, नहीं के लिए 2 दबाइए।",
        )

    async def verify_response(notification_id: str, response: VerifyResponse, session: str) -> None:
        f.verify_answers.append((notification_id, response, session))

    for name, fn in [
        ("verify_context", verify_context),
        ("verify_response", verify_response),
        ("transcribe", transcribe),
        ("detect_language", detect_language),
        ("speak", speak),
        ("understand", understand),
        ("resolve", resolve),
        ("create_complaint", create_complaint),
        ("upload_recording", upload_recording),
        ("request_callback", request_callback),
        ("save_session", save_session),
    ]:
        monkeypatch.setattr(services, name, fn)
    monkeypatch.setattr(agent.settings, "no_input_ms", 1500)
    monkeypatch.setattr(agent.settings, "language_menu", False)  # see the language tests
    monkeypatch.setattr(agent.settings, "ai_replies", False)  # see the AI wording tests
    return f


def U(category=None, landmark=None, injury=None, emergency=False) -> UnderstandResult:
    return UnderstandResult(
        category=category,
        injury=injury,
        emergency=emergency,
        landmark_text=landmark,
        summary_en="s",
        confidence=0.9,
        method="keywords",
        missing_fields=[],
    )


def loud(ms: int) -> bytes:
    n = ms * 8
    return struct.pack(f"<{n}h", *([3000, -3000] * (n // 2)))


def quiet(ms: int) -> bytes:
    return b"\x00" * (ms * 16)


class Phone:
    """The caller's side: sends audio frames, records what comes back."""

    def __init__(self, ws: Any, provider: TelephonyProvider) -> None:
        self.ws, self.provider = ws, provider
        self.got: list[dict[str, Any]] = []
        self.closed = asyncio.Event()
        self.reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            async for raw in self.ws:
                self.got.append(json.loads(raw))
        except websockets.ConnectionClosed:
            pass
        self.closed.set()

    async def start(self) -> None:
        if self.provider is TelephonyProvider.VOBIZ:
            msg = {"event": "start", "start": {"callId": "c1", "streamId": "st"}}
        else:
            msg = {"event": "start", "stream_sid": "st", "start": {"call_sid": "c1", "from": "+91"}}
        await self.ws.send(json.dumps(msg))

    async def audio(self, pcm: bytes, frame_ms: int = 100) -> None:
        step = frame_ms * 16
        for i in range(0, len(pcm), step):
            frame = base64.b64encode(pcm[i : i + step]).decode()
            await self.ws.send(json.dumps({"event": "media", "media": {"payload": frame}}))
            await asyncio.sleep(0.001)  # let the agent's tasks run, as on a real line

    async def say(self, ms: int = 600) -> None:
        """Speak, then stay quiet long enough for the agent to take the turn."""
        await self.audio(loud(ms) + quiet(agent.settings.utterance_silence_ms + 200))

    async def press(self, digit: str) -> None:
        await self.ws.send(json.dumps({"event": "dtmf", "dtmf": {"digit": digit}}))

    def events(self, name: str) -> list[dict[str, Any]]:
        return [m for m in self.got if m.get("event") == name]


async def until(cond, timeout: float = 3.0) -> None:
    for _ in range(int(timeout / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out waiting")


def url(port: int, session: str, provider: TelephonyProvider) -> str:
    return f"ws://127.0.0.1:{port}/ws?session={session}&mode=intake&provider={provider.value}"


@pytest.mark.parametrize("provider", [TelephonyProvider.EXOTEL, TelephonyProvider.VOBIZ])
async def test_whole_call_files_one_complaint_and_hangs_up(server, fakes, provider):
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    async with websockets.connect(url(server, "call1", provider)) as ws:
        phone = Phone(ws, provider)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))  # the greeting finishes playing
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
        assert "क्या समस्या Sony World Signal के पास है?" in fakes.spoken[1]  # is it the place?
        await phone.press("1")
        await until(lambda: len(fakes.spoken) == 3)
        assert "Sony World Signal के पास" in fakes.spoken[2]  # the read-back
        await phone.press("1")
        await until(lambda: len(fakes.filed) == 1)
        await until(lambda: len(fakes.spoken) == 5)  # filed message + replay menu
        await phone.press("2")  # decline replay and finish
        await until(lambda: len(fakes.spoken) == 6)
        await phone.audio(quiet(1500))  # goodbye plays, then the agent hangs up
        await asyncio.wait_for(phone.closed.wait(), 5)
    body = fakes.filed[0]
    assert body.session_id == "call1" and body.category == Category.WATER
    assert body.landmark_id == 9 and body.needs_review is False
    assert body.caller_phone == ("unknown" if provider is TelephonyProvider.VOBIZ else "+91")
    assert any("ए एस, एक शून्य शून्य पाँच" in text for text in fakes.spoken)
    audio_event = "playAudio" if provider is TelephonyProvider.VOBIZ else "media"
    assert len(phone.events(audio_event)) > 0
    await until(lambda: len(fakes.uploads) == 1)  # the caller's audio, for officers
    assert fakes.uploads[0][0] == "call1" and len(fakes.uploads[0][1]) > 0


@pytest.mark.parametrize(
    ("provider", "clear"),
    [(TelephonyProvider.EXOTEL, "clear"), (TelephonyProvider.VOBIZ, "clearAudio")],
)
async def test_caller_talking_over_a_prompt_stops_it(server, fakes, provider, clear):
    fakes.tts_ms = 5000  # a long greeting
    async with websockets.connect(url(server, "barge", provider)) as ws:
        phone = Phone(ws, provider)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(200) + loud(600))  # the caller starts talking at once
        await until(lambda: phone.events(clear) != [])
        assert phone.events(clear)[0].get("streamId" if clear == "clearAudio" else "stream_sid")


async def test_a_horn_during_a_prompt_does_not_cut_it_off(server, fakes):
    fakes.tts_ms = 5000  # a long greeting
    async with websockets.connect(url(server, "horn", TelephonyProvider.VOBIZ)) as ws:
        phone = Phone(ws, TelephonyProvider.VOBIZ)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(loud(300) + quiet(500))  # a horn: loud, but short
        await asyncio.sleep(0.2)
        assert phone.events("clearAudio") == []
        assert fakes.stt_langs == []  # nothing was sent to speech-to-text


async def test_keypad_during_a_prompt_also_stops_it(server, fakes):
    fakes.tts_ms = 5000
    async with websockets.connect(url(server, "keys", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(200))
        await phone.press("5")
        await until(lambda: phone.events("clear") != [])


async def test_silence_after_a_question_asks_again(server, fakes):
    async with websockets.connect(url(server, "quiet", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(2000))  # greeting (200 ms) + 1.5 s of nothing
        await until(lambda: len(fakes.spoken) == 2)
        assert fakes.spoken[1] == P.NOT_HEARD + P.ASK_ISSUE
        await phone.audio(quiet(2000))  # still nothing: a person will call back
        await until(lambda: fakes.callbacks != [])
        await phone.audio(quiet(1500))
        await asyncio.wait_for(phone.closed.wait(), 5)
    assert fakes.callbacks == [("quiet", CallbackReason.SILENCE)]
    assert fakes.spoken[-1] == callback_text(CallbackReason.SILENCE) and fakes.filed == []
    assert fakes.uploads == []  # nothing said, nothing kept
    assert fakes.sessions[-1]["outcome"] == "callback"


async def test_without_bulbul_the_recorded_clips_still_play(server, fakes):
    fakes.tts_down = True
    async with websockets.connect(url(server, "noTTS", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: len(phone.events("media")) >= len(agent.GREETING) // agent.CHUNK)
    sent = b"".join(base64.b64decode(m["media"]["payload"]) for m in phone.events("media"))
    assert sent == agent.pad_to_chunk(agent.GREETING)


async def test_nothing_is_filed_without_a_yes(server, fakes):
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha", "hello?"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    async with websockets.connect(url(server, "nofile", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 1)
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
        await phone.press("1")  # yes, that is the place
        await until(lambda: len(fakes.spoken) == 3)
        await phone.say()  # unclear: a reminder, not a filing
        await until(lambda: len(fakes.spoken) == 4)
        await phone.press("2")  # change it
        await until(lambda: len(fakes.spoken) == 5)
        await ws.send(json.dumps({"event": "stop"}))
        await asyncio.wait_for(phone.closed.wait(), 5)
    assert fakes.filed == []
    assert fakes.spoken[4] == P.WHICH_WRONG


async def test_fake_clients_still_get_the_greeting(server, fakes):
    exotel = f"ws://127.0.0.1:{server}/ws?session=f1&mode=intake"
    assert await fake_call(exotel) > 0
    vobiz = f"ws://127.0.0.1:{server}/ws?session=f2&mode=intake&provider=vobiz"
    assert await fake_vobiz.fake_call(vobiz) > 0
    assert fakes.filed == []  # silence alone never files a ticket


def test_prompts_are_whole_samples():
    for clip in (agent.WELCOME, agent.CONFIRM_PROMPT, agent.FILED_PROMPT, agent.CANCELLED_PROMPT):
        assert len(clip) > 16000 and len(clip) % 2 == 0  # > 1 s of 16-bit audio


def test_chunks_are_20ms_aligned():
    assert agent.CHUNK % 320 == 0 and agent.CHUNK >= 3200  # Exotel's minimum chunk
    assert agent.VOBIZ_CHUNK % 320 == 0 and agent.VOBIZ_CHUNK <= 960  # Vobiz: 20-60 ms


@pytest.mark.parametrize("n", [0, 1, 999, 3200, 3201, 20160])
def test_pad_to_chunk_makes_every_chunk_full(n):
    padded = agent.pad_to_chunk(b"\x01" * n)
    assert len(padded) % agent.CHUNK == 0
    assert padded[:n] == b"\x01" * n and set(padded[n:]) <= {0}


def test_message_shapes_per_provider():
    msg = json.loads(agent.media_message("st", b"\x00" * 960, TelephonyProvider.VOBIZ))
    assert msg["event"] == "playAudio" and msg["streamId"] == "st"
    assert msg["media"]["contentType"] == "audio/x-l16" and msg["media"]["sampleRate"] == 8000
    assert json.loads(agent.clear_message("st", TelephonyProvider.VOBIZ)) == {
        "event": "clearAudio",
        "streamId": "st",
    }
    assert json.loads(agent.clear_message("st", TelephonyProvider.EXOTEL)) == {
        "event": "clear",
        "stream_sid": "st",
    }


def test_parse_start_per_provider():
    exotel = {"event": "start", "stream_sid": "s", "start": {"call_sid": "c", "from": "+91"}}
    assert agent.parse_start(exotel, TelephonyProvider.EXOTEL) == ("s", "c", "+91")
    vobiz = {"event": "start", "start": {"streamId": "s", "callId": "c"}}
    assert agent.parse_start(vobiz, TelephonyProvider.VOBIZ) == ("s", "c", None)


async def test_slow_core_api_says_ek_second(server, fakes, monkeypatch):
    monkeypatch.setattr(agent.settings, "filler_after_ms", 100)
    fakes.understand_delay_s = 0.4
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    async with websockets.connect(url(server, "slow", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 1)
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 3)
    assert fakes.spoken[1] == P.ONE_SECOND
    assert "Sony World Signal के पास" in fakes.spoken[2]  # then the read-back, as usual


async def test_core_api_failing_twice_hands_the_call_to_a_person(server, fakes):
    fakes.understand_failures = 2
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    async with websockets.connect(url(server, "down", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 1)
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.filed) == 1)
    assert fakes.spoken[1] == P.ONE_SECOND  # once, before the retry
    body = fakes.filed[0]
    assert body.needs_review and body.callback_reason == CallbackReason.SYSTEM_ERROR
    assert body.transcript == "Sony World signal ke paas paani nahi aa raha"


async def test_one_failure_is_retried_silently_after_ek_second(server, fakes):
    fakes.understand_failures = 1
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    async with websockets.connect(url(server, "retry", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 1)
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 3)
    assert fakes.spoken[1] == P.ONE_SECOND and "Sony World Signal" in fakes.spoken[2]
    assert fakes.sessions[-1]["stage"] == "place_check"  # saved after the turn
    assert fakes.sessions[-1]["draft"]["category"] == "water"


async def test_final_state_is_saved_when_the_caller_hangs_up_during_the_goodbye(server, fakes):
    fakes.tts_ms = 5000  # a long goodbye
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    async with websockets.connect(url(server, "hangup", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 1)
        await phone.press("1")  # skip the long greeting
        await phone.audio(quiet(200))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
        await phone.press("1")  # yes, that is the place
        await until(lambda: len(fakes.spoken) == 3)
        await phone.press("1")
        await until(lambda: len(fakes.filed) == 1)
        await ws.send(json.dumps({"event": "stop"}))  # hangs up while the goodbye plays
        await asyncio.wait_for(phone.closed.wait(), 5)
    await until(lambda: fakes.sessions[-1]["outcome"] == "filed")


async def test_verify_call_press_2_sends_disputed_and_hangs_up(server, fakes):
    """We call the citizen after a resolve: "is it fixed?" -> 2 -> reopened, thanks, goodbye."""
    verify_url = url(server, "ver1", TelephonyProvider.VOBIZ).replace("mode=intake", "mode=verify")
    async with websockets.connect(verify_url) as ws:
        phone = Phone(ws, TelephonyProvider.VOBIZ)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 1)
        assert "ए एस, एक शून्य एक दो" in fakes.spoken[0] and "सड़क विभाग" in fakes.spoken[0]
        await phone.audio(quiet(300))
        await phone.press("2")
        await until(lambda: len(fakes.verify_answers) == 1)
        await phone.audio(quiet(1500))
        await asyncio.wait_for(phone.closed.wait(), 5)
    assert fakes.verify_answers == [
        ("00000000-0000-0000-0000-0000000000aa", VerifyResponse.DISPUTED, "ver1")
    ]
    assert "फिर से खोल दी गई" in fakes.spoken[-1]
    assert fakes.filed == []  # a verify call never files a complaint


async def test_language_menu_then_the_whole_call_is_in_kannada(server, fakes, monkeypatch):
    """Kannada 1: the greeting and read-back are Kannada, speech-to-text translates to English."""
    monkeypatch.setattr(agent.settings, "language_menu", True)
    fakes.heard += ["Water is not coming near Sony World signal"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    async with websockets.connect(url(server, "kn1", TelephonyProvider.VOBIZ)) as ws:
        phone = Phone(ws, TelephonyProvider.VOBIZ)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 5)  # the menu, each line in its language
        assert fakes.spoken_langs == ["kn-IN", "hi-IN", "en-IN", "ta-IN", "te-IN"]
        await phone.audio(quiet(300))
        await phone.press("1")
        await until(lambda: len(fakes.spoken) == 6)
        assert fakes.spoken_langs[5] == "kn-IN" and "ಆವಾಜ್ ಸೇತುಗೆ ಸ್ವಾಗತ" in fakes.spoken[5]
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 7)
        assert "Sony World Signal ಹತ್ತಿರ ಇದೆಯೇ?" in fakes.spoken[6]
        await phone.press("1")
        await until(lambda: len(fakes.spoken) == 8)
        assert "ನೀರಿನ ಸಮಸ್ಯೆ" in fakes.spoken[7] and fakes.stt_langs == ["kn-IN"]
        await phone.press("1")
        await until(lambda: len(fakes.filed) == 1)
        await until(lambda: len(fakes.spoken) == 10)  # filed message + replay menu
        await phone.press("2")
        await until(lambda: len(fakes.spoken) == 11)
        await phone.audio(quiet(1500))
        await asyncio.wait_for(phone.closed.wait(), 5)
    assert fakes.filed[0].lang == "kn-IN"
    assert any("ಎ ಎಸ್, ಒಂದು ಸೊನ್ನೆ ಸೊನ್ನೆ ಐದು" in text for text in fakes.spoken)
    assert set(fakes.spoken_langs[5:]) == {"kn-IN"}


async def test_caller_can_say_the_language(server, fakes, monkeypatch):
    monkeypatch.setattr(agent.settings, "language_menu", True)
    fakes.heard += ["English please"]
    async with websockets.connect(url(server, "en1", TelephonyProvider.VOBIZ)) as ws:
        phone = Phone(ws, TelephonyProvider.VOBIZ)
        await phone.start()
        await until(lambda: len(fakes.spoken) == 5)
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 6)
    assert fakes.spoken[5].startswith("Hello, welcome to Awaaz Setu")
    assert fakes.spoken_langs[5] == "en-IN"


# ---------------------------------------------------------------- AI wording (speech_ai)
@pytest.fixture
def ai(fakes, monkeypatch) -> dict[str, Any]:
    """The AI on: /phone/reply answers from `lines` (in order), /phone/is-place from `places`."""
    state: dict[str, Any] = {"lines": [], "asked": [], "places": [], "checked": []}

    async def reply(purpose, question, lang, caller_said="", known=None, need="") -> str:
        state["asked"].append((purpose, caller_said, known))
        line = state["lines"].pop(0) if state["lines"] else None
        if isinstance(line, Exception):
            raise line
        return line or ""

    async def is_place(text: str) -> bool:
        state["checked"].append(text)
        return state["places"].pop(0)

    monkeypatch.setattr(services, "reply", reply)
    monkeypatch.setattr(services, "is_place", is_place)
    monkeypatch.setattr(agent.settings, "ai_replies", True)
    return state


async def test_ai_words_the_read_back_and_the_keypad_line_stays(server, fakes, ai):
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.heard += ["हाँ, वहीं पर"]
    fakes.places += [[SONY]]
    ai["lines"] += ["तो आप Sony World Signal के पास पानी न आने की शिकायत कर रहे हैं।"]
    async with websockets.connect(url(server, "ai1", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])  # the greeting is never AI-worded
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
        assert ai["asked"] == []  # "is it near Sony World Signal?" is said word for word
        await phone.say()  # "yes, right there"
        await until(lambda: len(fakes.spoken) == 3)
    fakes.spoken.pop(1)
    purpose, caller_said, known = ai["asked"][0]
    assert purpose == "confirm" and caller_said == "हाँ, वहीं पर"
    assert (
        known["problem"] == EN.categories[Category.WATER] and known["place"] == "Sony World Signal"
    )
    assert fakes.spoken[1].startswith("तो आप Sony World Signal")
    assert fakes.spoken[1].endswith(P.CONFIRM_KEYS + P.CHANGE)  # pressing 1 still files


@pytest.mark.parametrize(
    "line",
    [
        RuntimeError("speech_ai down"),
        "",
        "ನೀವು ನೀರಿನ ಸಮಸ್ಯೆ ವರದಿ ಮಾಡುತ್ತಿದ್ದೀರಿ.",  # Kannada on a Hindi call
        "बहुत " * 200,  # a ramble
        "क्या आप सोनी वर्ल्ड के पास पानी की शिकायत कर रहे हैं?",  # a read-back must not ask
        "आप Silk Board के पास पानी की शिकायत कर रहे हैं।",  # a place the caller never gave
        "आप सोनी वर्ल्ड के पास पानी की शिकायत कर रहे हैं।",  # the place renamed
    ],
)
async def test_without_a_usable_ai_line_the_script_is_said(server, fakes, ai, line):
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    ai["lines"] += [line]
    async with websockets.connect(url(server, "ai2", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
        await phone.press("1")  # yes, that is the place
        await until(lambda: len(fakes.spoken) == 3)
    fakes.spoken.pop(1)
    assert "Sony World Signal के पास" in fakes.spoken[1]  # the fixed read-back
    assert fakes.spoken[1].endswith(P.CONFIRM_KEYS + P.CHANGE)


async def test_an_answer_that_is_not_a_place_is_asked_again(server, fakes, ai):
    fakes.heard += ["sadak mein bada gaddha hai", "mera naam Ravi hai", "Sony World signal"]
    fakes.understood += [U(Category.POTHOLE), U(), U(landmark="Sony World signal")]
    fakes.places += [[], [SONY]]  # no place in "mera naam Ravi hai"; then Sony World
    ai["places"] += [False]
    ai["lines"] += [
        "अरे, यह तो खतरनाक है। यह गड्ढा कहाँ है?",
        "धन्यवाद रवि जी। गड्ढा कहाँ है, पास का कोई सिग्नल या मंदिर बताइए?",
        "क्या किसी को चोट लगी? हाँ या ना बोलिए।",
    ]
    async with websockets.connect(url(server, "ai3", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)  # where is it?
        await phone.say()
        await until(lambda: len(fakes.spoken) == 3)  # "my name is Ravi": asked again
        assert ai["checked"] == ["mera naam Ravi hai"]
        assert ai["asked"][1][:2] == ("not_understood", "mera naam Ravi hai")
        assert fakes.spoken[2].startswith("धन्यवाद रवि जी")
        await phone.say()
        await until(lambda: len(fakes.spoken) == 4)  # a real place: is it near it?
        assert "Sony World Signal के पास है?" in fakes.spoken[3]
        await phone.press("1")
        await until(lambda: len(fakes.spoken) == 5)  # yes: on to the injury question
    assert ai["checked"] == ["mera naam Ravi hai"]  # a known place needs no check
    assert ai["asked"][2][0] == "ask_injury"


async def test_when_the_place_check_fails_the_answer_is_taken(server, fakes, ai):
    fakes.heard += ["sadak mein bada gaddha hai", "5th cross ke paas"]
    fakes.understood += [U(Category.POTHOLE), U()]
    ai["places"] += []  # is_place raises IndexError: the check is unavailable

    async with websockets.connect(url(server, "ai4", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
        await phone.say()
        await until(lambda: len(fakes.spoken) == 3)
    # Taken as the place, not yet an exact spot: the script's clarifying question.
    assert fakes.spoken[2] == place_clarify_prompt("hi-IN")


# ---------------------------------------------------------------- recording: both sides
def samples(audio: bytes) -> list[int]:
    return list(struct.unpack(f"<{len(audio) // 2}h", audio))


async def test_the_recording_has_the_agent_too_not_only_the_caller(server, fakes):
    fakes.heard += ["Sony World signal ke paas paani nahi aa raha"]
    fakes.understood += [U(Category.WATER, "Sony World signal")]
    fakes.places += [[SONY]]
    async with websockets.connect(url(server, "rec", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))  # the greeting (200 ms of fake speech) plays
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
        await phone.audio(quiet(500))  # the read-back plays
    await until(lambda: len(fakes.uploads) == 1)
    audio = samples(fakes.uploads[0][1])
    # The fake agent voice is samples of 1; the caller's speech is +-3000; silence is 0.
    assert audio[: 200 * 8] == [1] * (200 * 8)  # the greeting, from the first moment
    assert {3000, -3000} <= set(audio)  # the caller
    assert audio.count(1) >= 2 * 200 * 8  # greeting and read-back


async def test_what_the_caller_cut_off_is_not_in_the_recording():
    class Ws:
        async def send_text(self, text: str) -> None:
            pass

    call = agent.Call(ws=Ws(), session="s", provider=TelephonyProvider.EXOTEL)  # type: ignore[arg-type]
    await call.play(b"\x01\x00" * 8000)  # a 1-second prompt at stream time 0
    call.seg.feed(quiet(300))  # 300 ms later the caller talks over it
    await call.interrupt("speech")
    assert len(call.agent_track) == 300 * 16
    await call.play(b"\x02\x00" * 1600)  # 200 ms: the next prompt starts now, not at 1 s
    assert len(call.agent_track) == 500 * 16


# ---------------------------------------------------------------- noisy and unclear lines
async def test_speech_that_cannot_be_made_out_is_answered_at_once(server, fakes):
    fakes.heard += [""]  # speech-to-text: nothing
    async with websockets.connect(url(server, "noisy1", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))
        await phone.say(1000)
        await until(lambda: len(fakes.spoken) == 2)
    assert fakes.spoken[1] == unclear_text("hi-IN") + P.ASK_ISSUE


async def test_a_short_unreadable_sound_is_ignored(server, fakes):
    fakes.heard += [""]
    async with websockets.connect(url(server, "noisy2", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))
        await phone.say(400)  # a door, a horn: under 0.7 s
        await until(lambda: fakes.stt_langs == ["hi-IN"])
        await asyncio.sleep(0.2)
    assert fakes.spoken == [P.GREETING]


async def test_hello_gets_i_can_hear_you_and_the_question_again(server, fakes):
    fakes.heard += ["Hello? Can you hear me?"]
    async with websockets.connect(url(server, "hello", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))
        await phone.say()
        await until(lambda: len(fakes.spoken) == 2)
    assert fakes.spoken[1] == line_check_text("hi-IN") + P.ASK_ISSUE


async def test_wait_gives_the_caller_longer_before_asking_again(server, fakes, monkeypatch):
    monkeypatch.setattr(agent.settings, "no_input_ms", 500)
    monkeypatch.setattr(agent.settings, "hold_extra_ms", 1500)
    fakes.heard += ["ek minute ruko"]
    async with websockets.connect(url(server, "hold", TelephonyProvider.EXOTEL)) as ws:
        phone = Phone(ws, TelephonyProvider.EXOTEL)
        await phone.start()
        await until(lambda: fakes.spoken == [P.GREETING])
        await phone.audio(quiet(300))
        await until(lambda: len(fakes.sessions) == 1)  # the greeting's turn is saved
        await phone.say()
        # The turn is over once its state is saved; the silence clock is set right after.
        await until(lambda: len(fakes.spoken) == 2 and len(fakes.sessions) == 2)
        assert fakes.spoken[1] == hold_text("hi-IN")
        await phone.audio(quiet(1200))  # longer than no_input_ms: still waiting
        await asyncio.sleep(0.2)
        assert len(fakes.spoken) == 2
        await phone.audio(quiet(2500))  # well past the extra time: asked again
        await until(lambda: len(fakes.spoken) >= 3)  # (a second silence may follow at once)
    assert fakes.spoken[2].startswith(P.NOT_HEARD)
