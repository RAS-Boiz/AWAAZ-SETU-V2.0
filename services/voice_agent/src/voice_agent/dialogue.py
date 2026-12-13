"""The phone conversation as a pure state machine: no I/O, so every path is unit-tested.

The runner (app.py) does the I/O. It transcribes what the caller said, asks the Core API to
understand it (/understand) and to find the place (/geo/resolve), and feeds the results here.
The machine answers with actions: say something, file the complaint, log a callback, hang up.

    problem -> place -> (which place? keypad) -> "is it near X?" -> injury? -> read-back
        -> 1 = file / 2 = change
        read-back: 2 -> "place or complaint?" -> re-ask only that part

Rules (sprint plan, §6):
- A complaint is filed as confirmed only after an explicit yes (keypad 1 or a spoken "haan")
  to a read-back. Silence never counts as a yes.
- Emergencies (fire, live wire, ...): "call 112 now", the complaint is filed at once as
  critical, and the call ends. Nothing is asked first.
- Not understood twice -> numbered category options on the keypad.
- The place comes only from what the caller said: our landmark list, or a map-search spot
  whose own name they said. As soon as a spot is found the caller is asked "is it near X?";
  a no drops it (it is never offered again) and the place is asked again. Still no exact spot
  after the place asks: "our officer will call you back", the complaint is filed with a
  callback logged.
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
    LocationSource,
    PlacePoint,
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
    hold_text,
    keypad_only_text,
    line_check_text,
    location_detail_prompt,
    place_check_prompt,
    place_clarify_prompt,
    place_unclear_text,
    prompts,
    supported,
    unclear_text,
)

# Categories where the department needs to know whether someone was hurt (same as /understand).
INJURY_RELEVANT = {Category.POTHOLE, Category.DRAIN, Category.GARBAGE}
CATEGORY_CONFIDENCE = 0.6  # /understand caps very short sentences at 0.5: ask again instead
MAX_CHOICES = 3
MAX_CORRECTIONS = 2
ISSUE_MISSES_BEFORE_MENU = 2
MAX_ASKS = 2  # the problem or the injury is never asked a third time
# The place is asked until it is an exact spot on the map (a known landmark, or a spot the
# map search found), at most this many times; then an officer places it.
MAX_PLACE_ASKS = 6
MAX_DONT_KNOW = 2  # "I don't know" this many times to the place question: stop asking
# Noisy lines: speech that can't be made out, in a row. At the third the caller is asked for
# the keypad where a question takes keys, else an officer calls back; keypad questions give up
# at the fifth.
MAX_UNCLEAR = 3
MAX_UNCLEAR_KEYPAD = 5
MAX_LINE_CHECKS = 2  # "Hello? Can you hear me?" in a row; more counts as unclear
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
    PLACE_CHECK = "place_check"  # a spot was found: "is it near X?" 1 = yes / 2 = no
    INJURY = "injury"
    AMBULANCE = "ambulance"
    CONFIRM = "confirm"
    WHICH_WRONG = "which_wrong"  # the read-back was wrong: the place or the complaint?
    SUBMITTING = "submitting"  # waiting for the Core API (complaint or callback)
    REPLAY = "replay"  # ticket saved; caller may hear the summary again
    DONE = "done"


# Questions that can be answered on the keypad (a noisy line is asked for keys there).
KEYPAD_STAGES = {
    Stage.CONFIRM,
    Stage.INJURY,
    Stage.PLACE_CHECK,
    Stage.AMBULANCE,
    Stage.PICK_PLACE,
    Stage.CATEGORY_MENU,
    Stage.WHICH_WRONG,
    Stage.REPLAY,
}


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


# Only explicit corrections of a place. "No," or "not" alone is not one: "No, no one got
# hurt" answers the injury question (it was once saved as the location).
_PLACE_CORRECTIONS = (
    "wrong place", "wrong location", "not at ", "not in ", "not near ", "not on ",
    "it is actually", "it's actually", "actually it", "actually at", "actually in",
    "actually near", "instead", "galat jagah", "jagah galat", "गलत जगह", "जगह गलत",
)  # fmt: skip


def has_place_correction(text: str) -> bool:
    """The speaker rejected one location and supplied another in the same utterance."""
    folded = text.casefold()
    return any(marker in folded for marker in _PLACE_CORRECTIONS)


_PLACE_DONT_KNOW = (
    "dont know", "do not know", "don't know", "no idea", "not sure", "only the area",
    "only this area", "only know the area", "cant say", "can't say", "pata nahi", "nahi pata",
    "maloom nahi", "malum nahi", "पता नहीं", "नहीं पता", "मालूम नहीं",
)  # fmt: skip


def fold_place(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def says_dont_know(text: str) -> bool:
    """A short "I don't know" (Kannada, Tamil and Telugu arrive translated to English)."""
    folded = text.casefold().replace("’", "'")
    return len(folded.split()) <= 8 and any(phrase in folded for phrase in _PLACE_DONT_KNOW)


# ---------------------------------------------------------------- the machine
@dataclass
class Draft:
    category: Category | None = None
    injury: bool | None = None
    emergency: bool = False
    ambulance_requested: bool | None = None
    landmark_text: str | None = None  # the caller's words for the place
    landmark: LandmarkMatch | None = None  # the resolved place, if any
    point: PlacePoint | None = None  # an exact spot the map search found
    place_notes: list[str] = field(default_factory=list)  # every answer about the place
    summary_en: str = ""
    transcripts: list[str] = field(default_factory=list)
    filed_summary: str = ""


@dataclass
class Dialogue:
    max_misses: int = 4  # not understood, in total, before the human fallback
    max_turns: int = 14  # caller utterances, before the human fallback (place asks: up to 6)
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
    place_skipped: bool = False  # no exact spot after the place asks: an officer calls back
    checked_place: str | None = None  # the spot the caller said yes to (_place_key)
    rejected: list[str] = field(default_factory=list)  # spots the caller said no to
    dont_know: int = 0  # "I don't know" answers to the place question
    injury_skipped: bool = False  # asked twice without an answer: left unknown
    unclear: int = 0  # speech that couldn't be made out, in a row
    line_checks: int = 0  # "Hello? Can you hear me?", in a row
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
        place = d.point.name if d.point else d.landmark.name if d.landmark else d.landmark_text
        if place and (detail := self._detail()) and not d.point:
            place = f"{place}, near {detail}"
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
        if self.stage == Stage.INJURY and understood is not None and understood.landmark_text:
            return text
        return None

    @property
    def exact_place(self) -> bool:
        """The place is a spot an officer can go to: a known landmark or a map-search spot."""
        d = self.draft
        return d.point is not None or (d.landmark is not None and d.landmark.kind == "landmark")

    def wants_exact_place(self) -> bool:
        """Should this utterance's place words also be searched on the map (Ola Maps)?"""
        return self.stage in (Stage.ISSUE, Stage.LOCATION) and not self.exact_place

    def place_area(self) -> LandmarkMatch | None:
        """The area the caller named, to search near it."""
        d = self.draft
        return d.landmark if d.landmark is not None and d.landmark.kind == "area" else None

    def snapshot(self) -> dict[str, Any]:
        """The call so far, for Redis `session:{id}` (debugging and future resume)."""
        draft = self.draft
        d = {
            **asdict(draft),
            "landmark": draft.landmark.model_dump() if draft.landmark else None,
            "point": draft.point.model_dump() if draft.point else None,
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
            "checked_place": self.checked_place,
            "rejected": self.rejected,
            "dont_know": self.dont_know,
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
        point: PlacePoint | None = None,
    ) -> list[Action]:
        """`place_ok=False`: the AI judged that this answer to "where is it?" is not a place
        ("my name is Ravi", "I don't know"), so it is asked again instead of read back.
        `point`: the exact spot the map search found for this utterance's place words."""
        text = " ".join(text.split())
        if self.stage == Stage.LANGUAGE:
            return self.on_language(text)
        before, was = self._progress(), self.stage
        actions = self._utterance(text, understood, matches, place_ok, point)
        if not text or self.stage in (Stage.SUBMITTING, Stage.DONE):
            return actions
        # The place question has its own limit (MAX_PLACE_ASKS): a caller trying to describe
        # the spot is not going round in circles.
        if self._progress() != before or was == Stage.LOCATION:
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
            d.point.name if d.point else None,
            len(d.place_notes),
            self.dont_know,
            d.injury,
            tuple(m.landmark_id for m in self.choices),
            self.place_skipped,
            self.checked_place,
            len(self.rejected),
            self.injury_skipped,
            self.corrections,
        )

    def _utterance(
        self,
        text: str,
        understood: UnderstandResult | None,
        matches: list[LandmarkMatch] | None,
        place_ok: bool,
        point: PlacePoint | None = None,
    ) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE) or not text:
            return []  # noise or an empty transcript: keep listening
        self.silences = self.unclear = self.line_checks = 0
        self.turns += 1
        self.draft.transcripts.append(text)
        matches = matches or []

        if understood is not None and understood.emergency and self.needs_understanding():
            return self._emergency(text, understood, matches, point)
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

        if self.stage == Stage.PLACE_CHECK:
            answer = yes_no(text)
            if answer is None:
                answer = {"1": True, "2": False}.get(spoken_digit(text) or "")
            return self._place_checked(answer) if answer is not None else self._missed()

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
            # Callers sometimes correct the place while answering the injury question: keep it
            # when a place was heard (the LLM named one, or a known place matched). "No, no one
            # got hurt" names no place, so it can't replace the location.
            if understood is not None and (understood.landmark_text or matches):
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
        return self._absorb(text, understood, matches, place_ok, point)

    def on_core_down(self, text: str) -> list[Action]:
        """/understand failed even after "ek second" and a retry: hand the call to a person."""
        text = " ".join(text.split())
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        if text:
            self.draft.transcripts.append(text)
        return self._human(CallbackReason.SYSTEM_ERROR)

    def on_digit(self, digit: str) -> list[Action]:
        self.silences = self.unclear = self.line_checks = 0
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
        if self.stage == Stage.PLACE_CHECK and digit in ("1", "2"):
            return self._place_checked(digit == "1")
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

    def on_unclear(self) -> list[Action]:
        """The caller spoke but nothing could be made out (a noisy or broken line): say so at
        once and ask again; then the keypad, or an officer calls back."""
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        if self.stage == Stage.LANGUAGE:
            return self.on_silence()  # the menu again, then the default language
        self.unclear += 1
        keypad = self.stage in KEYPAD_STAGES
        if self.unclear >= (MAX_UNCLEAR_KEYPAD if keypad else MAX_UNCLEAR):
            if self.stage == Stage.REPLAY:
                return self._finish_replay()
            return self._human(CallbackReason.NOISY_LINE)
        if keypad and self.unclear >= MAX_UNCLEAR:
            return [Say("keypad_only", keypad_only_text(self.lang) + self._short_question())]
        return [Say("unclear", unclear_text(self.lang) + self._short_question())]

    def on_line_check(self) -> list[Action]:
        """ "Hello? Can you hear me?": not an answer. Say we can, and ask again."""
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        if self.stage == Stage.LANGUAGE:
            return self._language_menu()
        self.line_checks += 1
        if self.line_checks > MAX_LINE_CHECKS:  # they may not hear us: treat it as unclear
            return self.on_unclear()
        return [Say("line_check", line_check_text(self.lang) + self._short_question())]

    def on_hold(self) -> list[Action]:
        """ "Wait, one minute": not an answer. Say so; the runner waits longer than usual."""
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return [Say("hold", hold_text(self.lang))]

    def _short_question(self) -> str:
        """The question again, without the whole read-back."""
        if self.stage == Stage.CONFIRM:
            return self.p.CONFIRM_AGAIN + self.p.CHANGE
        return self._question()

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
            landmark_text=self._place_record(),
            needs_review=submit.needs_review,
            callback_reason=submit.callback,
            **self._point_fields(),
        )

    def _point_fields(self) -> dict[str, Any]:
        d = self.draft
        if d.point is None or (d.landmark is not None and d.landmark.kind == "landmark"):
            return {}
        return {
            "lat": d.point.lat,
            "lng": d.point.lng,
            "accuracy_m": d.point.accuracy_m,
            "location_source": LocationSource.PLACE_SEARCH,
        }

    def _place_record(self) -> str | None:
        """What the caller said about the place, and what the map search found, for the
        officer: "Marathahalli; Nagarjuna restaurant [map: Nagarjuna, Outer Ring Road]"."""
        d = self.draft
        text = d.landmark_text
        if d.point is not None and self._point_fields():
            found = d.point.name + (f", {d.point.address}" if d.point.address else "")
            text = f"{text or d.point.name} [map: {found}]"
        return text[:2000] if text else None

    # -- internals
    def _absorb(
        self,
        text: str,
        understood: UnderstandResult,
        matches: list[LandmarkMatch],
        place_ok: bool = True,
        point: PlacePoint | None = None,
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
        if self._take_place(text, understood, matches, place_ok, point):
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
        point: PlacePoint | None = None,
    ) -> bool:
        d = self.draft
        named = understood.landmark_text if understood is not None else None
        matches, point = self._fresh(matches, point)
        if self.stage == Stage.LOCATION:
            if says_dont_know(text) and not matches and point is None:
                self.dont_know += 1  # an answer: asked once more, or given up (_next)
                return True
            if not (place_ok or named or matches or point):
                return False  # not a place: asked again
            self._add_place(text, matches, point)
            return True
        # Named with the problem (ISSUE), or a correction while answering the injury question.
        place = named or (text if matches else None)
        if not place:
            return False
        d.place_notes, d.landmark_text, d.landmark, d.point = [place], place, None, point
        self.choices = []
        if len(matches) == 1:
            d.landmark = matches[0]
            if has_place_correction(text):
                d.landmark_text = d.place_notes[0] = matches[0].name
        elif len(matches) > 1:
            self.choices = matches[:MAX_CHOICES]
        return True

    def _add_place(self, text: str, matches: list[LandmarkMatch], point: PlacePoint | None) -> None:
        """One more answer about the place: keep it, and keep the most exact place found."""
        d = self.draft
        d.place_notes.append(text)
        d.landmark_text = "; ".join(d.place_notes)
        landmarks = [m for m in matches if m.kind == "landmark"]
        if len(landmarks) == 1:
            d.landmark, d.point = landmarks[0], None
        elif len(landmarks) > 1:
            self.choices = landmarks[:MAX_CHOICES]
        elif point is not None:
            d.point = point
            if len(matches) == 1:  # the area it is in
                d.landmark = matches[0]
        elif len(matches) == 1:
            d.landmark = matches[0]  # an area, perhaps a smaller one inside the first
        elif len(matches) > 1:
            self.choices = matches[:MAX_CHOICES]

    def _emergency(
        self,
        text: str,
        understood: UnderstandResult,
        matches: list[LandmarkMatch],
        point: PlacePoint | None = None,
    ) -> list[Action]:
        """Call 112, file now (critical), end the call: no questions in an emergency."""
        d = self.draft
        d.emergency = True
        d.category = understood.category or d.category or Category.OTHER
        d.summary_en = understood.summary_en or d.summary_en
        if understood.injury is not None:
            d.injury = understood.injury
        self._take_place(text, understood, matches, point=point)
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
        if match.kind == "landmark":
            self.draft.point = None
            self.checked_place = self._place_key()  # the caller picked it: no need to ask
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
        if self.exact_place and self.checked_place != self._place_key():
            # Said word for word (never worded by the AI): the caller hears the exact name.
            self.stage = Stage.PLACE_CHECK
            return [Say("check_place", place_check_prompt(self.lang, self._spot_name()))]
        if not self.exact_place and not self.place_skipped:
            if self._asked_enough(Stage.LOCATION) or self.dont_know >= MAX_DONT_KNOW:
                return self._give_up_place()
            self.stage = Stage.LOCATION
            self._count(Stage.LOCATION)
            return [self._ask_place()]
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
        limit = MAX_PLACE_ASKS if stage == Stage.LOCATION else MAX_ASKS
        return self.asked.get(stage.value, 0) >= limit

    def _ask_place(self) -> Say:
        """Where is it? Then, until it is an exact spot: a clarifying question that builds on
        what the caller already said."""
        d = self.draft
        if not d.place_notes and d.landmark is None:
            return self._ask("ask_location", self.p.ASK_LOCATION)
        area = d.landmark.name if d.landmark is not None else None
        said = d.landmark_text or area
        if area and not self._detail():
            text = location_detail_prompt(self.lang, area)
        else:
            text = place_clarify_prompt(self.lang)
        meaning = (
            f"So far the caller said the place is: {said}. That is not yet an exact spot on "
            "the map. Ask for one more specific detail: a nearby shop, school, temple, bus "
            "stop, junction or the name of the road. If they only know the area, they can "
            "say so."
        )
        return Say("ask_location", text, ai=AiLine("ask_location", meaning, need="location"))

    def _give_up_place(self) -> list[Action]:
        """No exact spot after the place asks: say an officer will call back (a callback is
        logged with the complaint, see _submit), and carry on with the rest."""
        self.place_skipped = True
        return [Say("place_unclear", place_unclear_text(self.lang)), *self._next()]

    def _detail(self) -> str | None:
        """The caller's latest words about the place beyond the area's own name."""
        d = self.draft
        if d.landmark is None or d.landmark.kind != "area":
            return None  # an exact landmark needs no more words; no area: the words are all
        area = fold_place(d.landmark.name)
        for note in reversed(d.place_notes):
            if area not in fold_place(note):
                return note
        return None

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
            Stage.PLACE_CHECK: place_check_prompt(self.lang, self._spot_name()),
            Stage.CONFIRM: self._readback(),
            Stage.WHICH_WRONG: self.p.WHICH_WRONG,
        }.get(self.stage, self.p.ASK_ISSUE)

    def _missed(self) -> list[Action]:
        if self.stage == Stage.LOCATION:  # the place has its own limit, not the misses
            if self._asked_enough(Stage.LOCATION) or self.dont_know >= MAX_DONT_KNOW:
                return self._give_up_place()
            self._count(Stage.LOCATION)
            ask = self._ask_place()
            text = self.p.NOT_UNDERSTOOD + ask.text
            meaning = ask.ai.question if ask.ai else text
            return [
                Say("not_understood", text, ai=AiLine("not_understood", meaning, need="location"))
            ]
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
        if self.place_skipped:  # no exact spot: an officer calls the caller back for it
            return [Submit(needs_review=False, callback=CallbackReason.PLACE_UNCLEAR)]
        return [Submit(needs_review=False)]

    def _place_key(self) -> str | None:
        """Which exact spot the place is now, to remember a yes or a no to it."""
        d = self.draft
        if d.landmark is not None and d.landmark.kind == "landmark":
            return f"landmark:{d.landmark.landmark_id}"
        if d.point is not None:
            return f"map:{fold_place(d.point.name)}"
        return None

    def _spot_name(self) -> str:
        d = self.draft
        if d.landmark is not None and d.landmark.kind == "landmark":
            return d.landmark.name
        return d.point.name if d.point is not None else ""

    def place_name(self) -> str | None:
        """The place's name as the caller will hear it read back: the spot, else the area."""
        d = self.draft
        if self.exact_place:
            return self._spot_name()
        return d.landmark.name if d.landmark is not None else None

    def _fresh(
        self, matches: list[LandmarkMatch], point: PlacePoint | None
    ) -> tuple[list[LandmarkMatch], PlacePoint | None]:
        """Leave out the spots the caller already said no to."""
        if not self.rejected:
            return matches, point
        kept = [
            m
            for m in matches
            if m.kind != "landmark" or f"landmark:{m.landmark_id}" not in self.rejected
        ]
        if point is not None and f"map:{fold_place(point.name)}" in self.rejected:
            point = None
        return kept, point

    def _place_checked(self, right: bool) -> list[Action]:
        """The caller's answer to "is it near X?"."""
        key, d = self._place_key(), self.draft
        if right:
            self.checked_place = key
            return self._next()
        if key is not None:
            self.rejected.append(key)
        if d.landmark is not None and d.landmark.kind == "landmark":
            d.landmark = None
        d.point = None
        return self._next()  # asks the place again (it counts toward MAX_PLACE_ASKS)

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
            self.checked_place = None  # the new place is checked again
            d.landmark_text, d.landmark, d.point, d.place_notes = None, None, None, []
            self.stage, self.place_skipped, self.dont_know = Stage.LOCATION, False, 0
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
        if d.point is not None and not (d.landmark is not None and d.landmark.kind == "landmark"):
            return p.near.format(name=d.point.name)
        if d.landmark is not None:
            words = p.in_area if d.landmark.kind == "area" else p.near
            name = d.landmark.name
            if d.landmark.kind == "area" and (detail := self._detail()):
                name = f"{name}, near {detail}"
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
