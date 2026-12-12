"""The phone conversation as a pure state machine: no I/O, so every path is unit-tested.

The runner (app.py) does the I/O. It transcribes what the caller said, asks the Core API to
understand it (/understand) and to find the place (/geo/resolve), and feeds the results here.
The machine answers with actions: say something, file the complaint, log a callback, hang up.

    problem -> place -> (which place? keypad) -> injury? -> read-back -> 1 = file / 2 = change
        read-back: 2 -> "place or complaint?" -> re-ask only that part

Rules (sprint plan, §6):
- A complaint is filed as confirmed only after an explicit yes (keypad 1 or a spoken "haan")
  to a read-back. Silence never counts as a yes.
- Emergencies (fire, live wire, ...): "call 112 now", the complaint is filed at once as
  critical, and the call ends. Nothing is asked first.
- Not understood twice -> numbered category options on the keypad.
- A wrong read-back -> "is the place wrong or the complaint?" -> only that is asked again,
  at most twice.
- Loop breaker: the same question is never asked a third time (the problem -> keypad menu;
  the place or the injury -> skipped, an officer completes it); three turns in a row that
  change nothing, more than 8 turns, or the keypad menu missed twice -> human fallback.
- Human fallback (not understood, two silences, still wrong after two corrections, the Core
  API down, the call too long, a loop): "our staff will call you within 30 minutes". What the caller
  said is saved as a needs-review complaint for an officer, with a callback logged; if
  nothing usable was said, only the callback is logged.
"""

import math
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from awaaz_contracts.models import (
    CallbackReason,
    Category,
    ComplaintCreated,
    CreateComplaint,
    LandmarkMatch,
    UnderstandResult,
    VerifyResponse,
)
from voice_agent.lang import (
    ENGLISH,
    HI,
    HINDI,
    LANGUAGE_MENU,
    LANGUAGE_NAMES,
    LANGUAGES,
    Prompts,
    location_detail_prompt,
    prompts,
    supported,
)

# Categories where the department needs to know whether someone was hurt (same as /understand).
INJURY_RELEVANT = {Category.POTHOLE, Category.DRAIN, Category.GARBAGE}
CATEGORY_CONFIDENCE = 0.6  # /understand caps very short sentences at 0.5: ask again instead
MAX_CHOICES = 3
MAX_CORRECTIONS = 2
ISSUE_MISSES_BEFORE_MENU = 2
MAX_ASKS = 2  # the problem, the place or the injury is never asked a third time
MAX_STALLED = 3  # caller turns in a row that change nothing -> a person calls back
MAX_MENU_MISSES = 2  # the keypad menu not answered twice -> a person calls back
# Keypad menu order (P.CATEGORY_MENU says the same numbers).
MENU = [
    Category.POTHOLE,
    Category.WATER,
    Category.GARBAGE,
    Category.STREETLIGHT,
    Category.DRAIN,
    Category.OTHER,
]


class Stage(StrEnum):
    LANGUAGE = "language"  # intake calls: Kannada 1, Hindi 2, English 3, Tamil 4, Telugu 5
    ISSUE = "issue"  # what is the problem (the greeting asks for the problem and the place)
    CATEGORY_MENU = "category_menu"  # not understood twice: keypad 1-6
    LOCATION = "location"
    PICK_PLACE = "pick_place"  # several landmarks matched: keypad 1/2/3
    INJURY = "injury"
    AMBULANCE = "ambulance"
    CONFIRM = "confirm"
    WHICH_WRONG = "which_wrong"  # the read-back was wrong: the place or the complaint?
    SUBMITTING = "submitting"  # waiting for the Core API (complaint or callback)
    REPLAY = "replay"  # ticket saved; caller may hear the summary again
    DONE = "done"


class Outcome(StrEnum):
    FILED = "filed"
    EMERGENCY = "emergency"  # filed at once as critical; the caller was told to call 112
    HUMAN_FALLBACK = "human_fallback"  # filed for review, callback logged
    CALLBACK = "callback"  # nothing usable said: only a callback logged
    CANCELLED = "cancelled"
    FAILED = "failed"  # the Core API refused or was down
    # Verify calls (we call the citizen after the ticket is resolved).
    CONFIRMED = "confirmed"  # it is fixed
    DISPUTED = "disputed"  # it is not fixed
    NO_ANSWER = "no_answer"  # no usable answer: the Core API calls again later


@dataclass(frozen=True)
class AiLine:
    """This line may be worded by the AI (speech_ai /phone/reply) from what the caller just
    said. `Say.text` stays the fallback; `tail` (keypad instructions) is always said as is."""

    purpose: str  # ask_issue, ask_location, ask_injury, not_understood, confirm, fix_*
    question: str  # the script's line without the tail: the meaning to keep
    tail: str = ""
    need: str = ""  # not_understood: what is still missing (issue, location, injury, confirm)


@dataclass(frozen=True)
class Say:
    key: str  # prompt name: for logs and to pick a recorded clip if speech synthesis fails
    text: str
    lang: str | None = None  # None: the call's language
    ai: AiLine | None = None


@dataclass(frozen=True)
class Submit:
    needs_review: bool
    callback: CallbackReason | None = None  # human fallback: log a callback with it


@dataclass(frozen=True)
class RequestCallback:
    """Log a callback without a complaint (nothing usable was said)."""

    reason: CallbackReason


@dataclass(frozen=True)
class Hangup:
    outcome: Outcome


@dataclass(frozen=True)
class Answer:
    """Verify call: send the citizen's answer to the Core API."""

    response: VerifyResponse


Action = Say | Submit | RequestCallback | Answer | Hangup


# ---------------------------------------------------------------- what the caller hears
# Every line lives in lang.py, per language. Hindi names kept for existing callers.
P = HI
CALLBACK_INTRO = HI.callback_intro
CATEGORY_HI = HI.categories
DEPARTMENT_HI = HI.departments
DIGITS_HI = HI.digits


def spell_ticket(number: str, lang: str = HINDI) -> str:
    """ "AS-1005" -> "ए एस, एक शून्य शून्य पाँच": digit by digit, so it can be written down."""
    p = prompts(lang)
    digits = " ".join(p.digits[int(c)] for c in number if c.isdigit())
    return f"{p.ticket_prefix}, {digits}"


def within_words(deadline: datetime | None, now: datetime, lang: str = HINDI) -> str | None:
    """ "2 दिन के अंदर" / "36 घंटे के अंदर"; None when there's no deadline or it has passed."""
    if deadline is None:
        return None
    hours = math.ceil((deadline - now).total_seconds() / 3600)
    if hours <= 0:
        return None
    p = prompts(lang)
    if hours <= 48 and hours % 24:
        return p.hours.format(n=hours)
    return p.days.format(n=round(hours / 24))


def department_words(department: str, lang: str = HINDI) -> str:
    return prompts(lang).departments.get(department, department)


def routing_text(
    department: str, deadline: datetime | None, now: datetime, lang: str = HINDI
) -> str:
    if not department:
        return ""
    p = prompts(lang)
    text = p.routed.format(department=department_words(department, lang))
    if within := within_words(deadline, now, lang):
        text += p.deadline.format(within=within)
    return text


def filed_text(created: ComplaintCreated, now: datetime | None = None, lang: str = HINDI) -> str:
    """Ticket number (twice), how many people reported it, the department and the deadline."""
    now = now or datetime.now(UTC)
    p = prompts(lang)
    spoken = spell_ticket(created.ticket_number, lang)
    head = p.duplicate.format(count=created.reporter_count) if created.is_duplicate else p.filed
    route = routing_text(created.department, created.deadline_at, now, lang)
    return head + route + p.ticket.format(spoken=spoken)


def emergency_filed_text(created: ComplaintCreated, lang: str = HINDI) -> str:
    return prompts(lang).emergency_filed.format(spoken=spell_ticket(created.ticket_number, lang))


def callback_text(
    reason: CallbackReason, ticket_number: str | None = None, lang: str = HINDI
) -> str:
    p = prompts(lang)
    text = p.callback_intro[reason]
    if ticket_number:
        text += p.recorded.format(spoken=spell_ticket(ticket_number, lang))
    return text + p.CALLBACK + p.thanks


# ---------------------------------------------------------------- yes / no from speech
_NO = {
    "नहीं", "नही", "ना", "नो", "गलत", "मत",
    "nahi", "nahin", "nai", "na", "no", "nope", "galat", "mat", "wrong", "not", "incorrect",
    "ಇಲ್ಲ", "ಬೇಡ", "ತಪ್ಪು", "illa", "beda", "tappu",
    "இல்லை", "வேண்டாம்", "தவறு", "illai", "vendam", "thavaru",
    "కాదు", "లేదు", "వద్దు", "తప్పు", "kaadu", "kadu", "ledu", "vaddu",
}  # fmt: skip
_YES = {
    "हाँ", "हां", "हा", "हाँजी", "हांजी", "जी", "सही", "ठीक", "बिल्कुल", "ओके", "यस", "हम्म",
    "haan", "han", "ha", "haanji", "ji", "sahi", "theek", "thik", "bilkul", "ok", "okay", "yes",
    "yeah", "yep", "correct", "right", "fixed", "done",
    "ಹೌದು", "ಸರಿ", "houdu", "haudu", "sari",
    "ஆமாம்", "ஆம்", "சரி", "aamaam", "aamam", "aam", "seri",
    "అవును", "సరే", "avunu", "sare",
}  # fmt: skip
_CANCEL = {"रद्द", "कैंसिल", "कैंसल", "cancel", "radd"}
_DONT_KNOW = ("पता नहीं", "पता नही", "मालूम नहीं", "pata nahi", "pata nahin", "maloom nahi",
              "malum nahi", "don't know", "dont know")  # fmt: skip
_PLACE_WORDS = ("जगह", "जगा", "लोकेशन", "पता गलत", "jagah", "jaga", "place", "location", "address")
_ISSUE_WORDS = (
    "शिकायत", "समस्या", "प्रॉब्लम", "shikayat", "samasya", "problem", "complaint", "issue",
)  # fmt: skip
_DIGIT_WORDS = {
    "1": ("1", "एक", "ek", "one", "ಒಂದು", "ஒன்று", "ఒకటి"),
    "2": ("2", "दो", "do", "two", "ಎರಡು", "இரண்டு", "రెండు"),
    "3": ("3", "तीन", "teen", "three", "ಮೂರು", "மூன்று", "మూడు"),
    "4": ("4", "चार", "char", "chaar", "four", "ನಾಲ್ಕು", "நான்கு", "నాలుగు"),
    "5": ("5", "पाँच", "पांच", "panch", "paanch", "five", "ಐದು", "ஐந்து", "ఐదు"),
    "6": ("6", "छह", "छः", "छे", "chhah", "chhe", "six", "ಆರು", "ஆறு", "ఆరు"),
}


def _words(text: str) -> set[str]:
    return set(re.sub(r"[।|,.!?\"']", " ", text.casefold()).split())


def wants_cancel(text: str) -> bool:
    return bool(_words(text) & _CANCEL)


def yes_no(text: str) -> bool | None:
    """True / False for a clear spoken yes / no; None when it's neither. "No" wins ("सही नहीं")."""
    folded = text.casefold()
    if any(p in folded for p in _DONT_KNOW):
        return None  # "पता नहीं" is "I don't know", not "no"
    words = _words(folded)
    if words & _NO or "बदल" in folded or "badal" in folded:  # "change it"
        return False
    if words & _YES:
        return True
    return None


def spoken_digit(text: str) -> str | None:
    """ "तीन" / "3" / "teen" -> "3", when exactly one keypad digit is said."""
    words = _words(text)
    said = {d for d, forms in _DIGIT_WORDS.items() if words & set(forms)}
    return said.pop() if len(said) == 1 else None


def chosen_language(text: str) -> str | None:
    """ "Kannada" / "ಕನ್ನಡ" / "मुझे हिंदी चाहिए" / "3" -> a supported language, else None."""
    folded = text.casefold()
    named = {lang for lang, names in LANGUAGE_NAMES.items() if any(n in folded for n in names)}
    if len(named) == 1:
        return named.pop()
    digit = spoken_digit(text)
    if digit and 1 <= int(digit) <= len(LANGUAGES):
        return LANGUAGES[int(digit) - 1]
    return None


def which_wrong(text: str) -> str | None:
    """ "place" / "issue" for "जगह गलत है" / "शिकायत गलत है"; None when unclear."""
    folded = text.casefold()
    place = any(w in folded for w in _PLACE_WORDS)
    issue = any(w in folded for w in _ISSUE_WORDS)
    if place != issue:
        return "place" if place else "issue"
    return None


def has_place_correction(text: str) -> bool:
    """The speaker rejected one location and supplied another in the same utterance."""
    folded = text.casefold()
    return any(
        marker in folded
        for marker in (
            "not ",
            "isn't",
            "isnt",
            "no,",
            "no it is",
            "no it was",
            "actually",
            "instead",
            "galat jagah",
            "nahi,",
            "nahin,",
            "गलत जगह",
            "नहीं,",
        )
    )


# ---------------------------------------------------------------- the machine
@dataclass
class Draft:
    category: Category | None = None
    injury: bool | None = None
    emergency: bool = False
    ambulance_requested: bool | None = None
    landmark_text: str | None = None  # the caller's words for the place
    landmark: LandmarkMatch | None = None  # the resolved place, if any
    landmark_detail: str | None = None  # a road, junction or building within a broad area
    location_detail_asked: bool = False
    summary_en: str = ""
    transcripts: list[str] = field(default_factory=list)
    filed_summary: str = ""


@dataclass
class Dialogue:
    max_misses: int = 4  # not understood, in total, before the human fallback
    max_turns: int = 8  # caller utterances, before the human fallback
    lang: str = HINDI  # what the caller hears (and the complaint's language)
    choose_language: bool = False  # intake calls start with the language menu
    stage: Stage = Stage.ISSUE
    draft: Draft = field(default_factory=Draft)
    choices: list[LandmarkMatch] = field(default_factory=list)
    silences: int = 0  # in a row, at this question
    misses: int = 0
    issue_misses: int = 0  # misses at "what is the problem": the second opens the keypad menu
    turns: int = 0
    corrections: int = 0  # "the place / the complaint was wrong" so far
    asked: dict[str, int] = field(default_factory=dict)  # times each question was asked
    stalled: int = 0  # caller turns in a row that changed nothing
    menu_misses: int = 0
    place_skipped: bool = False  # asked twice without a place: an officer places it
    injury_skipped: bool = False  # asked twice without an answer: left unknown
    callback: CallbackReason | None = None  # set when the human fallback started
    outcome: Outcome | None = None

    @property
    def p(self) -> Prompts:
        return prompts(self.lang)

    # -- what the runner asks before feeding an utterance
    def needs_understanding(self) -> bool:
        return self.stage in (Stage.ISSUE, Stage.CATEGORY_MENU, Stage.LOCATION, Stage.INJURY)

    def collected(self) -> dict[str, Any]:
        d = self.draft
        return {
            "category": d.category.value if d.category else None,
            "location": d.landmark_text,
            "injury": d.injury,
        }

    def known(self) -> dict[str, str | bool | None]:
        """The complaint so far, in English, for the AI that words the next line."""
        d = self.draft
        place = d.landmark.name if d.landmark else d.landmark_text
        if d.landmark_detail and place:
            place = f"{place}, near {d.landmark_detail}"
        return {
            "problem": prompts(ENGLISH).categories[d.category] if d.category else None,
            "summary": d.summary_en or None,
            "place": place,
            "injured": d.injury,
        }

    def place_query(self, text: str, understood: UnderstandResult | None) -> str | None:
        """The words to look up in the landmark list, if this utterance may name a place."""
        if self.stage == Stage.PICK_PLACE:
            return text
        if self.stage == Stage.ISSUE:
            return understood.landmark_text if understood is not None else None
        if self.stage == Stage.LOCATION:
            # Search the full location answer, not only the LLM's extracted place field. The
            # alias matcher can find a contained bus stop or locality the model omitted.
            return text
        if self.stage == Stage.INJURY and understood is not None:
            if understood.landmark_text or has_place_correction(text):
                return text
        return None

    def snapshot(self) -> dict[str, Any]:
        """The call so far, for Redis `session:{id}` (debugging and future resume)."""
        draft = self.draft
        d = {
            **asdict(draft),
            "landmark": draft.landmark.model_dump() if draft.landmark else None,
        }
        return {
            "lang": self.lang,
            "stage": self.stage.value,
            "turns": self.turns,
            "misses": self.misses,
            "silences": self.silences,
            "corrections": self.corrections,
            "asked": self.asked,
            "stalled": self.stalled,
            "place_skipped": self.place_skipped,
            "injury_skipped": self.injury_skipped,
            "callback": self.callback.value if self.callback else None,
            "outcome": self.outcome.value if self.outcome else None,
            "draft": {**d, "category": d["category"].value if d["category"] else None},
        }

    # -- events
    def start(self) -> list[Action]:
        if self.choose_language:
            self.stage = Stage.LANGUAGE
            return self._language_menu()
        self.asked = {Stage.ISSUE.value: 1}  # the greeting asks for the problem
        return [Say("greeting", self.p.GREETING)]

    def on_language(self, text: str, detected: str | None = None) -> list[Action]:
        """The caller answered the language menu by voice: a language's name or number, or
        failing that the language speech-to-text heard them speak."""
        text = " ".join(text.split())
        if self.stage != Stage.LANGUAGE or not text:
            return []
        self.turns += 1
        chosen = chosen_language(text) or supported(detected)
        if chosen is None:
            self.misses += 1
            if self.misses >= 2:
                return self._greet(HINDI)
            return self._language_menu()
        return self._greet(chosen)

    def on_utterance(
        self,
        text: str,
        understood: UnderstandResult | None = None,
        matches: list[LandmarkMatch] | None = None,
        place_ok: bool = True,
    ) -> list[Action]:
        """`place_ok=False`: the AI judged that this answer to "where is it?" is not a place
        ("my name is Ravi", "I don't know"), so it is asked again instead of read back."""
        text = " ".join(text.split())
        if self.stage == Stage.LANGUAGE:
            return self.on_language(text)
        before = self._progress()
        actions = self._utterance(text, understood, matches, place_ok)
        if not text or self.stage in (Stage.SUBMITTING, Stage.DONE):
            return actions
        if self._progress() != before:
            self.stalled = 0
            return actions
        self.stalled += 1
        if self.stalled >= MAX_STALLED:  # going round in circles: a person takes over
            return self._human(CallbackReason.NOT_UNDERSTOOD)
        return actions

    def _progress(self) -> tuple[Any, ...]:
        """What the call has established: a turn that leaves this unchanged went nowhere."""
        d = self.draft
        return (
            self.stage,
            d.category,
            d.landmark_text,
            d.landmark.landmark_id if d.landmark else None,
            d.landmark_detail,
            d.location_detail_asked,
            d.injury,
            tuple(m.landmark_id for m in self.choices),
            self.place_skipped,
            self.injury_skipped,
            self.corrections,
        )

    def _utterance(
        self,
        text: str,
        understood: UnderstandResult | None,
        matches: list[LandmarkMatch] | None,
        place_ok: bool,
    ) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE) or not text:
            return []  # noise or an empty transcript: keep listening
        self.silences = 0
        self.turns += 1
        self.draft.transcripts.append(text)
        matches = matches or []

        if understood is not None and understood.emergency and self.needs_understanding():
            return self._emergency(text, understood, matches)
        if self.turns > self.max_turns and self.stage not in (Stage.CONFIRM, Stage.WHICH_WRONG):
            return self._human(CallbackReason.NOT_UNDERSTOOD)

        if self.stage == Stage.CONFIRM:
            if wants_cancel(text):
                return self._cancel()
            answer = yes_no(text)
            if answer is True:
                return self._submit()
            if answer is False:
                return self._decline()
            return self._missed()

        if self.stage == Stage.AMBULANCE:
            answer = yes_no(text)
            if answer is None:
                answer = {"1": True, "2": False}.get(spoken_digit(text) or "")
            return self._set_ambulance(answer) if answer is not None else self._missed()

        if self.stage == Stage.REPLAY:
            return self.on_digit(spoken_digit(text) or "")

        if self.stage == Stage.WHICH_WRONG:
            if wants_cancel(text):
                return self._cancel()
            part = which_wrong(text) or {"1": "place", "2": "issue"}.get(spoken_digit(text) or "")
            return self._fix(part) if part else self._missed()

        if self.stage == Stage.PICK_PLACE:
            chosen = next(
                (m for m in matches for c in self.choices if m.landmark_id == c.landmark_id),
                None,
            )
            if chosen is None and (n := spoken_digit(text)) and int(n) <= len(self.choices):
                chosen = self.choices[int(n) - 1]
            if chosen is None:
                return self._missed()
            return self._choose(chosen)

        if self.stage == Stage.CATEGORY_MENU:
            digit = spoken_digit(text)
            category = MENU[int(digit) - 1] if digit else None
            if category is None and understood is not None:
                category = understood.category  # any confidence: they named it on request
            if category is None:
                return self._missed()
            self.draft.category = category
            if understood is not None and understood.summary_en:
                self.draft.summary_en = understood.summary_en
            return self._next()

        if self.stage == Stage.INJURY:
            # Callers often correct the place while answering the injury question. Resolve
            # and keep that correction instead of discarding it because this turn was about
            # injury. The full utterance was sent through /geo/resolve above.
            if understood is not None and (understood.landmark_text or has_place_correction(text)):
                self._take_place(text, understood, matches)
            answer = understood.injury if understood is not None else None
            if answer is None:
                answer = yes_no(text)
            if answer is None:
                return self._missed()
            self.draft.injury = answer
            return self._next()

        # ISSUE or LOCATION
        if understood is None:
            return self._missed()
        return self._absorb(text, understood, matches, place_ok)

    def on_core_down(self, text: str) -> list[Action]:
        """/understand failed even after "ek second" and a retry: hand the call to a person."""
        text = " ".join(text.split())
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        if text:
            self.draft.transcripts.append(text)
        return self._human(CallbackReason.SYSTEM_ERROR)

    def on_digit(self, digit: str) -> list[Action]:
        self.silences = 0
        if self.stage == Stage.LANGUAGE:
            if digit.isdigit() and 1 <= int(digit) <= len(LANGUAGES):
                return self._greet(LANGUAGES[int(digit) - 1])
            return self._language_menu()
        if self.stage == Stage.CONFIRM:
            return self._submit() if digit == "1" else self._decline() if digit == "2" else []
        if self.stage == Stage.WHICH_WRONG:
            if digit == "3":
                return self._cancel()
            part = {"1": "place", "2": "issue"}.get(digit)
            return self._fix(part) if part else []
        if self.stage == Stage.CATEGORY_MENU:
            if digit.isdigit() and 1 <= int(digit) <= len(MENU):
                self.draft.category = MENU[int(digit) - 1]
                return self._next()
            return self._missed()
        if self.stage == Stage.INJURY and digit in ("1", "2"):
            self.draft.injury = digit == "1"
            return self._next()
        if self.stage == Stage.AMBULANCE and digit in ("1", "2"):
            return self._set_ambulance(digit == "1")
        if self.stage == Stage.REPLAY:
            if digit == "1":
                return [
                    Say("repeat_ticket", self.draft.filed_summary),
                    Say("replay_options", self.p.REPLAY_OPTIONS),
                ]
            if digit == "2":
                return self._finish_replay()
            return [Say("replay_options", self.p.REPLAY_INVALID)]
        if self.stage == Stage.PICK_PLACE and digit.isdigit():
            n = int(digit)
            if 1 <= n <= len(self.choices):
                return self._choose(self.choices[n - 1])
            if n == 0:  # none of these: keep the caller's words, an officer places it
                self.choices = []
                return self._next()
        return []

    def on_silence(self) -> list[Action]:
        """No speech for a while after a question finished playing."""
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        self.silences += 1
        if self.stage == Stage.REPLAY and self.silences >= 2:
            return self._finish_replay()
        if self.stage == Stage.LANGUAGE:  # no choice: carry on in the default language
            return self._language_menu() if self.silences < 2 else self._greet(HINDI)
        if self.silences < 2:
            return [Say("not_heard", self.p.NOT_HEARD + self._question())]
        return self._human(CallbackReason.SILENCE)

    def on_timeout(self) -> list[Action]:
        """The call went on too long: hand it to a person."""
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        if self.stage == Stage.REPLAY:
            return self._finish_replay()
        return self._human(CallbackReason.TOO_LONG)

    def on_submitted(self, created: ComplaintCreated, now: datetime | None = None) -> list[Action]:
        if self.callback is not None:
            text = callback_text(self.callback, created.ticket_number, self.lang)
            return self._end(Outcome.HUMAN_FALLBACK, text, key="callback_filed")
        if self.draft.emergency:
            text = emergency_filed_text(created, self.lang)
            return self._offer_replay(Outcome.EMERGENCY, text, created)
        return self._offer_replay(Outcome.FILED, filed_text(created, now, self.lang), created)

    def on_submit_failed(self) -> list[Action]:
        return self._end(Outcome.FAILED, self.p.FAILED)

    def on_callback_logged(self) -> list[Action]:
        assert self.callback is not None
        return self._end(
            Outcome.CALLBACK, callback_text(self.callback, lang=self.lang), key="callback"
        )

    def complaint(self, session_id: str, caller: str, submit: Submit) -> CreateComplaint:
        d = self.draft
        return CreateComplaint(
            session_id=session_id,
            caller_phone=caller,
            transcript=" / ".join(
                d.transcripts
                + (
                    [f"Ambulance assistance requested: {'yes' if d.ambulance_requested else 'no'}"]
                    if d.ambulance_requested is not None
                    else []
                )
            ),
            category=d.category or Category.OTHER,
            lang=self.lang,
            injury=bool(d.injury),
            emergency=d.emergency,
            summary_en=d.summary_en,
            landmark_id=d.landmark.landmark_id if d.landmark else None,
            landmark_text=d.landmark_text,
            needs_review=submit.needs_review,
            callback_reason=submit.callback,
        )

    # -- internals
    def _absorb(
        self,
        text: str,
        understood: UnderstandResult,
        matches: list[LandmarkMatch],
        place_ok: bool = True,
    ) -> list[Action]:
        d = self.draft
        learned = False
        # After "sorry, what is the problem? pothole, water, ..." a one-word answer is a
        # direct reply to the question, as in the keypad menu: short sentences score 0.5.
        asked_again = self.stage == Stage.ISSUE and self.issue_misses > 0
        sure = understood.confidence >= CATEGORY_CONFIDENCE or asked_again
        if (
            understood.category is not None
            and sure
            and (d.category is None or self.stage == Stage.ISSUE)
        ):
            d.category, learned = understood.category, True
            d.summary_en = understood.summary_en or d.summary_en
        if understood.injury is not None and d.injury is None:
            d.injury, learned = understood.injury, True
        if self._take_place(text, understood, matches, place_ok):
            learned = True
        if not learned:
            return self._missed()
        return self._next()

    def _take_place(
        self,
        text: str,
        understood: UnderstandResult | None,
        matches: list[LandmarkMatch],
        place_ok: bool = True,
    ) -> bool:
        d = self.draft
        named = understood.landmark_text if understood is not None else None
        place = named or (
            text
            if self.stage == Stage.LOCATION and place_ok
            else text
            if matches or has_place_correction(text)
            else None
        )
        if not place:
            return False
        if self.stage == Stage.LOCATION and d.landmark is not None and d.landmark.kind == "area":
            folded = re.sub(r"[^\w\s]", "", text.casefold()).strip()
            if folded in {
                "dont know",
                "do not know",
                "no idea",
                "only this area",
                "only the area",
                "not sure",
                "pata nahi",
                "nahi pata",
                "maloom nahi",
                "mujhe nahi pata",
            }:
                d.landmark_detail = None
                return True
            d.landmark_text = f"{d.landmark_text or d.landmark.name}, {text}"
            if len(matches) > 1:
                self.choices = matches[:MAX_CHOICES]
                d.landmark_detail = text
                return True
            exact = next((match for match in matches if match.kind == "landmark"), None)
            if exact is not None:
                d.landmark = exact
                d.landmark_detail = None
            elif len(matches) == 1 and matches[0].name != d.landmark.name:
                # A more specific named locality (for example Green Glen Layout inside
                # Bellandur) is still an area, but its point is a better map approximation.
                d.landmark = matches[0]
                d.landmark_text = matches[0].name if has_place_correction(text) else text
                d.landmark_detail = None
            else:
                d.landmark_detail = text
            return True
        if self.stage in (Stage.ISSUE, Stage.INJURY) and d.landmark is not None:
            d.landmark_detail, d.location_detail_asked = None, False
        d.landmark_text, d.landmark = place, None
        if len(matches) == 1:
            d.landmark = matches[0]
            if has_place_correction(text):
                d.landmark_text = matches[0].name
        elif len(matches) > 1:
            self.choices = matches[:MAX_CHOICES]
        return True

    def _emergency(
        self, text: str, understood: UnderstandResult, matches: list[LandmarkMatch]
    ) -> list[Action]:
        """Call 112, file now (critical), end the call: no questions in an emergency."""
        d = self.draft
        d.emergency = True
        d.category = understood.category or d.category or Category.OTHER
        d.summary_en = understood.summary_en or d.summary_en
        if understood.injury is not None:
            d.injury = understood.injury
        self._take_place(text, understood, matches)
        if self.choices:  # several places matched: no time to ask; an officer places it
            d.landmark, self.choices = None, []
        if d.injury is True:
            self.stage = Stage.AMBULANCE
            return [Say("emergency", self.p.EMERGENCY + self.p.ASK_AMBULANCE)]
        self.stage = Stage.SUBMITTING
        return [Say("emergency", self.p.EMERGENCY), Submit(needs_review=False)]

    def _set_ambulance(self, requested: bool) -> list[Action]:
        self.draft.ambulance_requested = requested
        if requested:
            self.draft.emergency = True
        if self.draft.emergency:
            self.stage = Stage.SUBMITTING
            return [Submit(needs_review=False)]
        return self._next()

    def _offer_replay(
        self, outcome: Outcome, filed_text_value: str, created: ComplaintCreated
    ) -> list[Action]:
        self.stage, self.outcome = Stage.REPLAY, outcome
        d, p = self.draft, self.p
        summary = ""
        if d.category is not None:
            summary = p.readback.format(
                category=p.categories[d.category], place=self._place_words()
            )
            if d.injury:
                summary += p.injured
        d.filed_summary = summary + p.ticket.format(
            spoken=spell_ticket(created.ticket_number, self.lang)
        )
        return [Say("filed", filed_text_value), Say("replay_options", self.p.REPLAY_OPTIONS)]

    def _finish_replay(self) -> list[Action]:
        return self._end(self.outcome or Outcome.FILED, self.p.thanks, key="thanks")

    def _language_menu(self) -> list[Action]:
        return [Say(f"language_{lang}", text, lang) for lang, text in LANGUAGE_MENU]

    def _greet(self, lang: str) -> list[Action]:
        """Language chosen: from here on everything is in it."""
        self.lang, self.stage = lang, Stage.ISSUE
        self.misses = self.silences = self.turns = 0
        self.asked = {Stage.ISSUE.value: 1}  # the greeting asks for the problem
        return [Say("greeting", self.p.GREETING)]

    def _choose(self, match: LandmarkMatch) -> list[Action]:
        self.draft.landmark, self.choices = match, []
        self.draft.landmark_detail = None
        return self._next()

    def _next(self) -> list[Action]:
        """Ask for the first thing still missing, or read the complaint back."""
        d = self.draft
        self.silences = 0
        if d.category is None:
            if self.stage == Stage.CATEGORY_MENU or self._asked_enough(Stage.ISSUE):
                self.stage = Stage.CATEGORY_MENU
                return [Say("category_menu", self.p.CATEGORY_MENU)]
            self.stage = Stage.ISSUE
            self._count(Stage.ISSUE)
            return [self._ask("ask_issue", self.p.ASK_ISSUE)]
        if self.choices:
            self.stage = Stage.PICK_PLACE
            return [Say("pick_place", self._choices_text())]
        if d.landmark is None and d.landmark_text is None and not self.place_skipped:
            if self._asked_enough(Stage.LOCATION):
                self.place_skipped = True  # filed without a place: an officer places it
                return self._next()
            self.stage = Stage.LOCATION
            self._count(Stage.LOCATION)
            return [self._ask("ask_location", self.p.ASK_LOCATION)]
        if d.landmark is not None and d.landmark.kind == "area" and not d.location_detail_asked:
            # A neighbourhood centre orients the map, but is too broad for a ward decision.
            # Give the caller one concise chance to name a road, junction or building.
            d.location_detail_asked = True
            self.stage = Stage.LOCATION
            self._count(Stage.LOCATION)
            area = d.landmark.name
            return [
                Say(
                    "ask_location",
                    location_detail_prompt(self.lang, area),
                    ai=AiLine(
                        "ask_location",
                        f"Ask for a nearby road, junction, building, or bus stop in {area}. "
                        "If they only know the area, accept it and keep the map point approximate.",
                        need="location",
                    ),
                )
            ]
        if d.category in INJURY_RELEVANT and d.injury is None and not self.injury_skipped:
            if self._asked_enough(Stage.INJURY):
                self.injury_skipped = True  # left unknown
                return self._next()
            self.stage = Stage.INJURY
            self._count(Stage.INJURY)
            return [self._ask("ask_injury", self.p.ASK_INJURY)]
        if d.injury is True and d.ambulance_requested is None:
            self.stage = Stage.AMBULANCE
            return [Say("ask_ambulance", self.p.ASK_AMBULANCE)]
        self.stage = Stage.CONFIRM
        tail = self.p.CONFIRM_KEYS + self.p.CHANGE
        summary = self._readback()[: -len(tail)]
        return [Say("confirm", summary + tail, ai=AiLine("confirm", summary, tail))]

    def _count(self, stage: Stage) -> None:
        self.asked[stage.value] = self.asked.get(stage.value, 0) + 1

    def _asked_enough(self, stage: Stage) -> bool:
        return self.asked.get(stage.value, 0) >= MAX_ASKS

    def _ask(self, key: str, text: str) -> Say:
        return Say(key, text, ai=AiLine(key, text))

    def _question(self) -> str:
        """The current question again (after silence or a miss)."""
        return {
            Stage.ISSUE: self.p.ASK_ISSUE,
            Stage.CATEGORY_MENU: self.p.CATEGORY_MENU,
            Stage.LOCATION: self.p.ASK_LOCATION,
            Stage.INJURY: self.p.ASK_INJURY,
            Stage.AMBULANCE: self.p.ASK_AMBULANCE,
            Stage.REPLAY: self.p.REPLAY_OPTIONS,
            Stage.PICK_PLACE: self._choices_text(),
            Stage.CONFIRM: self._readback(),
            Stage.WHICH_WRONG: self.p.WHICH_WRONG,
        }.get(self.stage, self.p.ASK_ISSUE)

    def _missed(self) -> list[Action]:
        self.misses += 1
        if self.misses >= self.max_misses:
            return self._human(CallbackReason.NOT_UNDERSTOOD)
        if self.stage == Stage.CONFIRM:  # a short reminder, not the whole read-back again
            tail = self.p.CONFIRM_AGAIN + self.p.CHANGE
            ai = AiLine(
                "not_understood", self.p.NOT_UNDERSTOOD + self.p.CONFIRM_AGAIN, tail, "confirm"
            )
            return [Say("confirm_again", self.p.NOT_UNDERSTOOD + tail, ai=ai)]
        if self.stage == Stage.CATEGORY_MENU:
            self.menu_misses += 1
            if self.menu_misses >= MAX_MENU_MISSES:
                return self._human(CallbackReason.NOT_UNDERSTOOD)
        if self.stage == Stage.ISSUE:
            self.issue_misses += 1
            if self.issue_misses >= ISSUE_MISSES_BEFORE_MENU or self._asked_enough(Stage.ISSUE):
                self.stage = Stage.CATEGORY_MENU
                return [Say("category_menu", self.p.NOT_UNDERSTOOD + self.p.CATEGORY_MENU)]
            self._count(Stage.ISSUE)
        if self.stage == Stage.LOCATION:
            if self._asked_enough(Stage.LOCATION):
                self.place_skipped = True
                return self._next()
            self._count(Stage.LOCATION)
        if self.stage == Stage.INJURY:
            if self._asked_enough(Stage.INJURY):
                self.injury_skipped = True
                return self._next()
            self._count(Stage.INJURY)
        text = self.p.NOT_UNDERSTOOD + self._question()
        if self.stage in (Stage.ISSUE, Stage.LOCATION, Stage.INJURY):  # no keypad options
            need = {Stage.ISSUE: "issue", Stage.LOCATION: "location"}.get(self.stage, "injury")
            return [Say("not_understood", text, ai=AiLine("not_understood", text, need=need))]
        return [Say("not_understood", text)]

    def _human(self, reason: CallbackReason) -> list[Action]:
        """Hand the call to a person: save what we have for review and log a callback."""
        self.callback, self.stage = reason, Stage.SUBMITTING
        if not self.draft.transcripts:
            return [RequestCallback(reason)]
        return [Submit(needs_review=True, callback=reason)]

    def _submit(self) -> list[Action]:
        self.stage = Stage.SUBMITTING
        return [Submit(needs_review=False)]

    def _decline(self) -> list[Action]:
        if self.corrections >= MAX_CORRECTIONS:
            return self._human(CallbackReason.CORRECTIONS)
        self.stage, self.silences = Stage.WHICH_WRONG, 0
        return [Say("which_wrong", self.p.WHICH_WRONG)]

    def _fix(self, part: str) -> list[Action]:
        """Forget only the wrong part and ask for it again."""
        d = self.draft
        self.corrections += 1
        self.misses = self.issue_misses = self.silences = 0
        self.choices = []
        if part == "place":
            d.landmark_text, d.landmark = None, None
            d.landmark_detail, d.location_detail_asked = None, False
            self.stage, self.place_skipped = Stage.LOCATION, False
            self.asked[Stage.LOCATION.value] = 1  # a fresh question, asked once now
            return [self._ask("fix_location", self.p.FIX_LOCATION)]
        d.category, d.summary_en, d.injury = None, "", None
        self.stage, self.injury_skipped = Stage.ISSUE, False
        self.asked[Stage.ISSUE.value] = 1
        self.asked.pop(Stage.INJURY.value, None)
        return [self._ask("fix_issue", self.p.FIX_ISSUE)]

    def _cancel(self) -> list[Action]:
        return self._end(Outcome.CANCELLED, self.p.CANCELLED, key="cancelled")

    def _end(self, outcome: Outcome, text: str, key: str | None = None) -> list[Action]:
        self.stage, self.outcome = Stage.DONE, outcome
        return [Say(key or outcome.value, text), Hangup(outcome)]

    def _place_words(self) -> str:
        d, p = self.draft, self.p
        if d.landmark is not None:
            words = p.in_area if d.landmark.kind == "area" else p.near
            name = d.landmark.name
            if d.landmark_detail:
                name = f"{name}, near {d.landmark_detail}"
            return words.format(name=name)
        return p.place_said.format(text=d.landmark_text) if d.landmark_text else p.no_place

    def _readback(self) -> str:
        d, p = self.draft, self.p
        category = p.categories[d.category or Category.OTHER]
        text = p.readback.format(category=category, place=self._place_words())
        if d.injury:
            text += p.injured
        return text + p.CONFIRM_KEYS + p.CHANGE

    def _choices_text(self) -> str:
        options = " ".join(
            self.p.choice.format(name=m.name, i=i) for i, m in enumerate(self.choices, start=1)
        )
        return self.p.choices.format(options=options)
