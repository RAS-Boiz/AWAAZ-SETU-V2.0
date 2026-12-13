"""Voice agent: the telephony media stream, turn-taking, and the complaint conversation.

Exotel (default) sends JSON messages: connected -> start (call details) -> many media
(base64 audio) -> dtmf (keypad) -> stop. We reply with `media` messages carrying base64 audio
and `clear` to stop what we're saying.

Vobiz (`?provider=vobiz`) sends start -> media -> dtmf with camelCase IDs (`streamId`,
`callId`), has no stop event (the socket just closes), and expects `playAudio` / `clearAudio`.
Both carry 8 kHz 16-bit mono PCM, so the same audio path serves either.

Two tasks per call:
- the receive loop: segments the caller's audio into utterances, notices interruptions
  (the caller talks over a prompt -> clear it) and silence after a question;
- the brain: one event at a time -> speech-to-text -> /understand + /geo/resolve ->
  the dialogue machine (dialogue.py) -> Bulbul speech or a recorded clip -> play.
  When the Core API is slow it says "ek second" and retries once; after each turn the call's
  state is saved to Redis as `session:{id}` (1 hour).
Closing the socket ends the call (Vobiz: nothing follows <Stream>; Exotel: the flow moves on).
"""

import asyncio
import base64
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from awaaz_contracts.models import (
    CallMode,
    LandmarkMatch,
    PlacePoint,
    TelephonyProvider,
    UnderstandResult,
)
from voice_agent import hearing, services
from voice_agent.audio import (
    BYTES_PER_MS,
    Segmenter,
    at_ms,
    condition,
    duration_ms,
    mix,
    place,
)
from voice_agent.dialogue import (
    CALLBACK_INTRO,
    Action,
    Answer,
    Dialogue,
    Hangup,
    P,
    RequestCallback,
    Say,
    Stage,
    Submit,
    callback_text,
    fold_place,
)
from voice_agent.lang import HINDI, LANGUAGE_MENU, PROMPTS, in_script
from voice_agent.settings import settings
from voice_agent.verify import VerifyDialogue

logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger("voice_agent")

ASSETS = Path(__file__).parent / "assets"
# Recorded clips (8 kHz 16-bit mono PCM; scripts/make_prompts.ps1). Used when Bulbul is down.
WELCOME = (ASSETS / "welcome.raw").read_bytes()
TONE = (ASSETS / "greeting.raw").read_bytes()  # "after the tone, tell us your complaint"
GREETING = WELCOME + TONE
CONFIRM_PROMPT = (ASSETS / "confirm.raw").read_bytes()  # "press 1 to register, 2 to cancel"
FILED_PROMPT = (ASSETS / "filed.raw").read_bytes()
CANCELLED_PROMPT = (ASSETS / "cancelled.raw").read_bytes()
# Prompt key -> recorded clip (Hindi only). A question without a clip is skipped when Bulbul
# is down: the silence rules then ask again, and the fallback offer ("press 1") has a clip.
FALLBACK_CLIPS = {
    "greeting": GREETING,
    "confirm": CONFIRM_PROMPT,
    "confirm_again": CONFIRM_PROMPT,
    "filed": FILED_PROMPT,
    "callback_filed": FILED_PROMPT,
    "cancelled": CANCELLED_PROMPT,
}
# Prompts that never change: synthesised once at startup, so the first caller doesn't wait.
STATIC_PROMPTS: list[tuple[str, str]] = [
    *((text, lang) for lang, text in LANGUAGE_MENU),
    *((p.GREETING, lang) for lang, p in PROMPTS.items() if lang != HINDI),
    *((p.ONE_SECOND, lang) for lang, p in PROMPTS.items() if lang != HINDI),
] + [
    (text, HINDI)
    for text in [
        P.GREETING,
        P.ASK_ISSUE,
        P.ASK_LOCATION,
        P.ASK_INJURY,
        P.NOT_HEARD + P.ASK_ISSUE,
        P.NOT_HEARD + P.ASK_LOCATION,
        P.NOT_UNDERSTOOD + P.ASK_ISSUE,
        P.NOT_UNDERSTOOD + P.ASK_LOCATION,
        P.NOT_UNDERSTOOD + P.CATEGORY_MENU,
        P.NOT_HEARD + P.CATEGORY_MENU,
        P.ONE_SECOND,
        P.EMERGENCY,
        P.WHICH_WRONG,
        P.FIX_ISSUE,
        P.FIX_LOCATION,
        P.CANCELLED,
        *(callback_text(reason) for reason in CALLBACK_INTRO),
    ]
]
# 8 kHz x 16-bit mono = 16 000 bytes/s. 3200 bytes = 200 ms. Exotel requires every chunk
# we send to be a multiple of 320 bytes and at least 3.2 KB, otherwise audio can gap.
CHUNK = 3200
# Vobiz asks for 20-60 ms frames: 960 bytes = 60 ms at 8 kHz 16-bit (a multiple of 320).
VOBIZ_CHUNK = 960


async def _warm_prompts() -> None:
    for text, lang in STATIC_PROMPTS:
        try:
            await services.speak(text, lang)
        except Exception as exc:
            log.warning("prompt warm-up stopped (speech_ai not ready?): %s", exc)
            return
    log.info("prompts ready: %d synthesised", len(STATIC_PROMPTS))


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    warm = asyncio.create_task(_warm_prompts())
    yield
    warm.cancel()


app = FastAPI(title="Awaaz Setu voice agent", lifespan=lifespan)


def chunk_size(provider: TelephonyProvider = TelephonyProvider.EXOTEL) -> int:
    return VOBIZ_CHUNK if provider is TelephonyProvider.VOBIZ else CHUNK


def media_message(
    stream_sid: str | None, audio: bytes, provider: TelephonyProvider = TelephonyProvider.EXOTEL
) -> str:
    payload = base64.b64encode(audio).decode()
    if provider is TelephonyProvider.VOBIZ:
        return json.dumps(
            {
                "event": "playAudio",
                "streamId": stream_sid,
                "media": {"contentType": "audio/x-l16", "sampleRate": 8000, "payload": payload},
            }
        )
    return json.dumps({"event": "media", "stream_sid": stream_sid, "media": {"payload": payload}})


def clear_message(stream_sid: str | None, provider: TelephonyProvider) -> str:
    """Drops whatever audio the provider still has queued: the caller interrupted us."""
    if provider is TelephonyProvider.VOBIZ:
        return json.dumps({"event": "clearAudio", "streamId": stream_sid})
    return json.dumps({"event": "clear", "stream_sid": stream_sid})


def pad_to_chunk(audio: bytes, chunk: int = CHUNK) -> bytes:
    """Pads with silence so the last chunk is a full chunk too (any recording length works)."""
    return audio + b"\x00" * (-len(audio) % chunk)


def parse_start(
    msg: dict[str, Any], provider: TelephonyProvider
) -> tuple[str | None, str | None, str | None]:
    """(stream id, call id, caller) from a `start` message."""
    start = msg.get("start") or {}
    if provider is TelephonyProvider.VOBIZ:
        # Vobiz's start has no caller number; the Core API stored it from the answer URL.
        return start.get("streamId") or msg.get("streamId"), start.get("callId"), None
    return (
        msg.get("stream_sid") or start.get("stream_sid"),
        start.get("call_sid"),
        start.get("from"),
    )


# ---------------------------------------------------------------- one call
@dataclass(frozen=True)
class Utterance:
    audio: bytes
    ended_at: float  # perf_counter when the caller stopped talking: for the latency log
    voiced_ms: float = 0.0  # how much of it was speech


@dataclass(frozen=True)
class Digit:
    digit: str


class Silence:
    pass


class Timeout:
    pass


Event = Utterance | Digit | Silence | Timeout


def _segmenter() -> Segmenter:
    return Segmenter(
        start_ms=settings.speech_start_ms,
        end_ms=settings.utterance_silence_ms,
        max_ms=settings.max_utterance_ms,
        barge_ms=settings.barge_in_ms,
        min_voiced_ms=settings.min_voiced_ms,
    )


@dataclass
class Call:
    ws: WebSocket
    session: str
    provider: TelephonyProvider
    stream_sid: str | None = None
    caller: str | None = None
    dialogue: Dialogue = field(default_factory=Dialogue)
    seg: Segmenter = field(default_factory=_segmenter)
    events: asyncio.Queue[Event] = field(default_factory=asyncio.Queue)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    play_end_ms: float = 0.0  # stream time when the audio we sent finishes playing
    listen_from_ms: float | None = None  # waiting for the caller since; None = busy
    recording: bytearray = field(default_factory=bytearray)  # the caller, on stream time
    agent_track: bytearray = field(default_factory=bytearray)  # what we played, on stream time
    heard_speech: bool = False
    timed_out: bool = False
    last_heard: str = ""  # what the caller said this turn: the AI words its reply to it
    paused_listen_ms: float | None = None  # the silence clock, held while a sound is checked

    @property
    def playing(self) -> bool:
        return self.seg.clock_ms < self.play_end_ms

    async def send(self, text: str) -> None:
        async with self.send_lock:
            await self.ws.send_text(text)

    async def play(self, audio: bytes) -> None:
        chunk = chunk_size(self.provider)
        audio = pad_to_chunk(audio, chunk)
        starts_ms = max(self.seg.clock_ms, self.play_end_ms)  # after what is still playing
        place(self.agent_track, at_ms(starts_ms), audio, settings.recording_max_bytes)
        self.play_end_ms = starts_ms + duration_ms(audio)
        for i in range(0, len(audio), chunk):
            await self.send(media_message(self.stream_sid, audio[i : i + chunk], self.provider))

    async def interrupt(self, why: str) -> None:
        if self.playing:
            self.play_end_ms = self.seg.clock_ms
            del self.agent_track[at_ms(self.seg.clock_ms) :]  # the rest was never heard
            await self.send(clear_message(self.stream_sid, self.provider))
            log.info("barge-in: session=%s by=%s stage=%s", self.session, why, self.dialogue.stage)


MAX_AI_LINE = 400  # characters: a longer AI line is a ramble; the script's line is said


def keeps_place(call: Call, line: str) -> bool:
    """The AI's read-back names the place exactly as found. The place comes only from what
    the caller said; an AI line that renames, translates or drops it is not said."""
    name = getattr(call.dialogue, "place_name", lambda: None)()
    return not name or fold_place(name) in fold_place(line)


async def wording(call: Call, action: Say, lang: str) -> tuple[str, bool]:
    """(what to say, worded by the AI?). The AI words the line from what the caller just said;
    when it is off, slow, fails, rambles or drifts into another language, the script's line."""
    ai = action.ai
    if ai is None or not settings.ai_replies:
        return action.text, False
    try:
        line = await services.reply(
            ai.purpose, ai.question, lang, call.last_heard, call.dialogue.known(), ai.need
        )
    except Exception as exc:
        log.warning("ai reply failed: session=%s prompt=%s error=%s", call.session, action.key, exc)
        return action.text, False
    asks = "?" in line or "？" in line
    if (
        not line
        or len(line) > MAX_AI_LINE
        or not in_script(line, lang)
        or (ai.purpose == "confirm" and asks)  # the read-back states; "press 1" asks
        or (ai.purpose == "confirm" and not keeps_place(call, line))
    ):
        log.warning(
            "ai reply refused: session=%s prompt=%s text=%r", call.session, action.key, line[:200]
        )
        return action.text, False
    tail = ai.tail
    return (line + " " + tail if tail else line), True


async def say(call: Call, action: Say) -> float:
    """Plays a prompt (Bulbul, else the recorded clip). Returns the synthesis time in ms."""
    t0 = time.perf_counter()
    lang = action.lang or call.dialogue.lang
    text, by_ai = await wording(call, action, lang)
    try:
        audio = await services.speak(text, lang)
    except Exception as exc:
        audio = FALLBACK_CLIPS.get(action.key, b"") if lang == HINDI else b""
        log.warning(
            "speech synthesis failed: session=%s prompt=%s fallback=%s error=%s",
            call.session,
            action.key,
            "clip" if audio else "none",
            exc,
        )
    tts_ms = (time.perf_counter() - t0) * 1000
    if audio:
        await call.play(audio)
    log.info("say: session=%s prompt=%s ai=%s text=%r", call.session, action.key, by_ai, text[:200])
    return tts_ms


async def perform(call: Call, actions: list[Action], timing: dict[str, float]) -> bool:
    """Carries out the machine's actions. True when the call should end."""
    for action in actions:
        if isinstance(action, Say):
            timing["tts_ms"] = timing.get("tts_ms", 0.0) + await say(call, action)
            if "first_audio_ms" not in timing and "ended_at" in timing:
                timing["first_audio_ms"] = (time.perf_counter() - timing["ended_at"]) * 1000
        elif isinstance(action, Submit):
            body = call.dialogue.complaint(call.session, call.caller or "unknown", action)
            try:
                created = await services.create_complaint(body)
                log.info(
                    "complaint filed: session=%s ticket=%s duplicate=%s reporters=%d "
                    "priority=%s department=%s review=%s callback=%s",
                    call.session,
                    created.ticket_number,
                    created.is_duplicate,
                    created.reporter_count,
                    created.priority,
                    created.department,
                    action.needs_review,
                    action.callback,
                )
                more = call.dialogue.on_submitted(created)
            except Exception:
                log.exception("complaint filing failed: session=%s", call.session)
                more = call.dialogue.on_submit_failed()
            if await perform(call, more, timing):
                return True
        elif isinstance(action, RequestCallback):
            transcript = " / ".join(call.dialogue.draft.transcripts)
            try:
                await services.request_callback(
                    call.session, call.caller or "unknown", action.reason, transcript
                )
                log.info("callback logged: session=%s reason=%s", call.session, action.reason)
                more = call.dialogue.on_callback_logged()
            except Exception:
                log.exception("callback logging failed: session=%s", call.session)
                more = call.dialogue.on_submit_failed()
            if await perform(call, more, timing):
                return True
        elif isinstance(action, Answer):
            verify = call.dialogue
            assert isinstance(verify, VerifyDialogue) and verify.context is not None
            try:
                await services.verify_response(
                    str(verify.context.notification_id), action.response, call.session
                )
                log.info("verify answer: session=%s response=%s", call.session, action.response)
                more = verify.on_answer_saved(action.response)
            except Exception:
                log.exception("verify answer failed: session=%s", call.session)
                more = verify.on_answer_failed()
            if await perform(call, more, timing):
                return True
        elif isinstance(action, Hangup):
            log.info("call outcome: session=%s outcome=%s", call.session, action.outcome)
            # Let the goodbye finish playing (stream time runs at call speed), then hang up.
            remaining_s = max(0.0, call.play_end_ms - call.seg.clock_ms) / 1000
            await asyncio.sleep(min(remaining_s + 0.5, 30.0))
            return True
    return False


class CoreUnavailable(Exception):
    pass


async def say_filler(call: Call, timing: dict[str, float]) -> None:
    """ "Ek second": once per turn, while the Core API is slow."""
    if timing.get("filler"):
        return
    timing["filler"] = 1
    await say(call, Say("one_second", call.dialogue.p.ONE_SECOND))
    if "first_audio_ms" not in timing and "ended_at" in timing:
        timing["first_audio_ms"] = (time.perf_counter() - timing["ended_at"]) * 1000


async def ask_core[T](
    call: Call, timing: dict[str, float], name: str, make: Callable[[], Awaitable[T]]
) -> T:
    """One Core API call: "ek second" if it is slow, and one retry if it fails."""
    for attempt in (1, 2):
        task = asyncio.ensure_future(make())
        if not timing.get("filler"):
            done, _ = await asyncio.wait({task}, timeout=settings.filler_after_ms / 1000)
            if not done:
                await say_filler(call, timing)
        try:
            return await task
        except Exception as exc:
            log.warning(
                "%s failed: session=%s attempt=%d error=%s", name, call.session, attempt, exc
            )
            if attempt == 1:
                await say_filler(call, timing)
    raise CoreUnavailable(name)


async def handle_utterance(
    call: Call, audio: bytes, timing: dict[str, float], voiced_ms: float | None = None
) -> list[Action]:
    d = call.dialogue
    t = time.perf_counter()
    heard_ms = duration_ms(audio)
    # Hum removed, a quiet voice brought up. In a thread: a long utterance takes ~0.4 s of
    # CPU, which would stall every call's audio on the event loop.
    audio = await asyncio.to_thread(condition, audio)
    if d.stage == Stage.LANGUAGE:  # the caller answered the language menu by voice
        try:
            text, heard_lang = await services.detect_language(audio)
        except Exception as exc:
            log.warning("speech-to-text failed: session=%s error=%s", call.session, exc)
            text, heard_lang = "", ""
        timing["stt_ms"] = (time.perf_counter() - t) * 1000
        log.info("language: session=%s text=%r heard=%s", call.session, text[:100], heard_lang)
        if not text.strip() or hearing.is_noise(text):
            voiced = heard_ms if voiced_ms is None else voiced_ms
            return d.on_unclear() if voiced >= settings.unclear_min_voiced_ms else []
        return d.on_language(text, heard_lang)
    try:
        text = await services.transcribe(audio, d.lang)
    except Exception as exc:
        log.warning("speech-to-text failed: session=%s error=%s", call.session, exc)
        text = ""
    timing["stt_ms"] = (time.perf_counter() - t) * 1000
    raw, text = text, hearing.clean(text)
    if not text or hearing.is_noise(text):
        voiced = heard_ms if voiced_ms is None else voiced_ms
        log.info(
            "unclear: session=%s stage=%s audio_ms=%.0f voiced_ms=%.0f text=%r",
            call.session,
            d.stage,
            heard_ms,
            voiced,
            raw[:60],
        )
        if voiced < settings.unclear_min_voiced_ms:
            return []  # a short sound (a horn, a door), not someone talking: keep listening
        return d.on_unclear()  # someone spoke, but it couldn't be made out
    if raw != text:
        log.info("cleaned: session=%s text=%r -> %r", call.session, raw[:200], text[:200])
    if kind := hearing.line_kind(text):
        log.info("line %s: session=%s stage=%s text=%r", kind, call.session, d.stage, text[:60])
        return d.on_hold() if kind == "hold" else d.on_line_check()
    call.last_heard = text
    understood: UnderstandResult | None = None
    if d.needs_understanding():
        t = time.perf_counter()
        collected = d.collected()
        try:
            understood = await ask_core(
                call, timing, "/understand", lambda: services.understand(text, collected, d.lang)
            )
        except CoreUnavailable:
            log.warning("handing over: session=%s /understand unavailable", call.session)
            return d.on_core_down(text)
        finally:
            timing["understand_ms"] = (time.perf_counter() - t) * 1000
    matches: list[LandmarkMatch] = []
    point: PlacePoint | None = None
    if query := d.place_query(text, understood):
        t = time.perf_counter()
        # Not yet an exact spot: also search the map (Ola Maps). Never in an emergency.
        precise = d.wants_exact_place() and not (understood is not None and understood.emergency)
        area = d.place_area()
        try:
            found = await ask_core(
                call, timing, "/geo/resolve", lambda: services.resolve(query, precise, area)
            )
            matches, point = found.matches, found.point
        except CoreUnavailable:
            pass  # the caller's words are kept; an officer places it
        timing["geo_ms"] = (time.perf_counter() - t) * 1000
    place_ok = point is not None or await check_place(call, text, understood, matches)
    log.info(
        "heard: session=%s stage=%s text=%r understood=%s places=%s map=%s place_ok=%s",
        call.session,
        d.stage,
        text[:300],
        understood.model_dump_json() if understood else None,
        [m.name for m in matches],
        point.name if point else None,
        place_ok,
    )
    return d.on_utterance(text, understood, matches, place_ok, point)


async def check_place(
    call: Call, text: str, understood: UnderstandResult | None, matches: list[LandmarkMatch]
) -> bool:
    """Asked "where is it?", the caller said something that is neither a known place nor has
    place words in it: the AI says whether it is a place at all ("my name is Ravi" is not).
    When it can't tell, the answer is taken as the place, as before."""
    d = call.dialogue
    if (
        not settings.ai_replies
        or d.stage != Stage.LOCATION
        or understood is None
        or understood.landmark_text
        or matches
    ):
        return True
    try:
        return await services.is_place(text)
    except Exception as exc:
        log.warning("place check failed: session=%s error=%s", call.session, exc)
        return True


async def save_session(call: Call) -> None:
    await services.save_session(
        call.session,
        {
            **call.dialogue.snapshot(),
            "provider": call.provider.value,
            "updated_at": time.time(),
        },
    )


async def brain(call: Call) -> None:
    """Handles one event at a time, so the dialogue never sees two turns at once."""
    if isinstance(call.dialogue, VerifyDialogue):
        try:
            call.dialogue.context = await services.verify_context(call.session)
        except Exception:
            log.exception("verify context unavailable: session=%s", call.session)
    if await perform(call, call.dialogue.start(), {}):
        return
    await save_session(call)
    call.listen_from_ms = call.play_end_ms
    while True:
        event = await call.events.get()
        call.listen_from_ms = None
        call.last_heard = ""
        stage = call.dialogue.stage
        timing: dict[str, float] = {}
        if isinstance(event, Utterance):
            timing["ended_at"] = event.ended_at
            actions = await handle_utterance(call, event.audio, timing, event.voiced_ms)
        elif isinstance(event, Digit):
            actions = call.dialogue.on_digit(event.digit)
        elif isinstance(event, Silence):
            actions = call.dialogue.on_silence()
        else:
            actions = call.dialogue.on_timeout()
        ended = await perform(call, actions, timing)
        await save_session(call)
        if ended:
            return
        if isinstance(event, Utterance):
            timing.pop("ended_at", None)
            log.info(
                "turn: session=%s stage=%s->%s %s",
                call.session,
                stage,
                call.dialogue.stage,
                " ".join(f"{k}={v:.0f}" for k, v in timing.items()),
            )
        # The silence clock starts when we stop talking, or now if there was nothing to say
        # (a sound that was ignored: the caller gets the full time again).
        call.listen_from_ms = max(call.play_end_ms, call.seg.clock_ms)
        if any(isinstance(a, Say) and a.key == "hold" for a in actions):
            call.listen_from_ms += settings.hold_extra_ms  # "wait, one minute": wait longer


def on_media(call: Call, chunk: bytes) -> None:
    """Receive-loop side: recording, segmentation, interruptions and the silence timer."""
    if len(call.recording) + len(chunk) <= settings.recording_max_bytes:
        call.recording.extend(chunk)
    started, utterance = call.seg.feed(chunk, playing=call.playing)
    if started:
        call.heard_speech = True
        call.paused_listen_ms, call.listen_from_ms = call.listen_from_ms, None
        if call.playing:
            asyncio.get_running_loop().create_task(call.interrupt("speech"))
    if utterance:
        call.events.put_nowait(Utterance(utterance, time.perf_counter(), call.seg.last_voiced_ms))
    elif utterance is not None:  # a blip (a horn, a door): not speech, keep waiting
        call.listen_from_ms, call.paused_listen_ms = call.paused_listen_ms, None
    if (
        call.listen_from_ms is not None
        and not call.seg.in_speech
        and call.seg.clock_ms - call.listen_from_ms >= settings.no_input_ms
    ):
        call.listen_from_ms = None
        call.events.put_nowait(Silence())
    if call.seg.clock_ms >= settings.max_call_ms and not call.timed_out:
        call.timed_out = True
        call.events.put_nowait(Timeout())


@app.get("/healthz")
async def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.websocket("/ws")
async def media_stream(
    ws: WebSocket,
    session: str,
    mode: str = CallMode.INTAKE.value,
    provider: str = TelephonyProvider.EXOTEL.value,
) -> None:
    await ws.accept()
    try:
        prov = TelephonyProvider(provider)
    except ValueError:
        log.warning("unknown provider %r, using exotel", provider)
        prov = TelephonyProvider.EXOTEL
    call = Call(ws=ws, session=session, provider=prov)
    if mode == CallMode.VERIFY.value:
        call.dialogue = VerifyDialogue()
    else:
        call.dialogue = Dialogue(choose_language=settings.language_menu)
    thinker: asyncio.Task[None] | None = None
    call_sid: str | None = None
    try:
        while True:
            receive = asyncio.ensure_future(ws.receive_text())
            waiting: set[asyncio.Future[Any]] = {receive}
            if thinker is not None:
                waiting.add(thinker)
            done, _ = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
            if receive not in done:  # the conversation is over: closing the socket hangs up
                receive.cancel()
                break
            msg: dict[str, Any] = json.loads(receive.result())
            event = msg.get("event")
            if event == "start" and thinker is None:
                call.stream_sid, call_sid, call.caller = parse_start(msg, prov)
                log.info(
                    "call started: session=%s provider=%s mode=%s call_sid=%s",
                    session,
                    prov.value,
                    mode,
                    call_sid,
                )
                thinker = asyncio.create_task(brain(call))
            elif event == "media":
                payload = (msg.get("media") or {}).get("payload")
                if not payload:
                    continue
                try:
                    chunk = base64.b64decode(payload, validate=True)
                except ValueError:
                    log.warning("invalid media payload: session=%s", session)
                    continue
                on_media(call, chunk)
            elif event == "dtmf":
                digit = str((msg.get("dtmf") or {}).get("digit", ""))
                log.info(
                    "keypad: session=%s digit=%s stage=%s", session, digit, call.dialogue.stage
                )
                await call.interrupt("keypad")
                call.events.put_nowait(Digit(digit))
            elif event == "stop":
                log.info("call stopped: session=%s call_sid=%s", session, call_sid)
                break
    except WebSocketDisconnect:
        log.info("socket closed: session=%s", session)
    finally:
        if thinker is not None:
            if not thinker.done():
                thinker.cancel()
            await asyncio.wait({thinker})  # never raises: the outcome is read below
            if not thinker.cancelled() and thinker.exception() is not None:
                log.error("dialogue crashed: session=%s", session, exc_info=thinker.exception())
            await save_session(call)  # the final state, even if the caller hung up mid-goodbye
        with suppress(Exception):
            await ws.close()
        d = call.dialogue
        log.info(
            "call ended: session=%s lang=%s outcome=%s stage=%s turns=%d audio_s=%.0f",
            session,
            d.lang,
            d.outcome,
            d.stage,
            d.turns,
            len(call.recording) / BYTES_PER_MS / 1000,
        )
        if call.heard_speech and d.draft.transcripts:
            try:
                # Both sides, so an officer can follow the conversation. Mixing a long call
                # takes a moment: off the event loop, so other calls don't stutter.
                both = await asyncio.to_thread(mix, bytes(call.recording), bytes(call.agent_track))
                await services.upload_recording(session, both)
                log.info("recording uploaded: session=%s", session)
            except (httpx.HTTPError, OSError) as exc:
                log.warning("recording upload failed: session=%s error=%s", session, exc)
