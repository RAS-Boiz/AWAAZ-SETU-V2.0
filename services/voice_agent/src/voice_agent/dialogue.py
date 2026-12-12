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
- Human fallback (not understood, two silences, still wrong after two corrections, the Core
  API down, the call too long): "our staff will call you within 30 minutes". What the caller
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

# Categories where the department needs to know whether someone was hurt (same as /understand).
INJURY_RELEVANT = {Category.POTHOLE, Category.DRAIN, Category.GARBAGE}
CATEGORY_CONFIDENCE = 0.6  # /understand caps very short sentences at 0.5: ask again instead
MAX_CHOICES = 3
MAX_CORRECTIONS = 2
ISSUE_MISSES_BEFORE_MENU = 2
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
    ISSUE = "issue"  # what is the problem (the greeting asks for the problem and the place)
    CATEGORY_MENU = "category_menu"  # not understood twice: keypad 1-6
    LOCATION = "location"
    PICK_PLACE = "pick_place"  # several landmarks matched: keypad 1/2/3
    INJURY = "injury"
    CONFIRM = "confirm"
    WHICH_WRONG = "which_wrong"  # the read-back was wrong: the place or the complaint?
    SUBMITTING = "submitting"  # waiting for the Core API (complaint or callback)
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
class Say:
    key: str  # prompt name: for logs and to pick a recorded clip if speech synthesis fails
    text: str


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


# ---------------------------------------------------------------- what the caller hears (hi-IN)
class P:
    GREETING = "नमस्ते, आवाज़ सेतु में आपका स्वागत है। कृपया अपनी समस्या बताइए, और बताइए कि वह कहाँ है।"
    ASK_ISSUE = "कृपया बताइए, क्या समस्या है? जैसे सड़क में गड्ढा, पानी, कचरा, स्ट्रीट लाइट या नाली।"
    CATEGORY_MENU = (
        "कृपया बटन दबाकर बताइए। सड़क में गड्ढे के लिए 1, पानी के लिए 2, कचरे के लिए 3, "
        "स्ट्रीट लाइट के लिए 4, नाली के लिए 5, और किसी दूसरी समस्या के लिए 6 दबाइए।"
    )
    ASK_LOCATION = "यह समस्या कहाँ है? पास की कोई जानी-मानी जगह बताइए, जैसे कोई सिग्नल, मंदिर या बस स्टॉप।"
    ASK_INJURY = (
        "क्या इस समस्या की वजह से किसी को चोट लगी है? "
        "हाँ के लिए 1 दबाइए, नहीं के लिए 2 दबाइए, या बोलकर बताइए।"
    )
    NOT_HEARD = "माफ़ कीजिए, मुझे आपकी आवाज़ नहीं आई। "
    NOT_UNDERSTOOD = "माफ़ कीजिए, मैं ठीक से समझ नहीं पाया। "
    ONE_SECOND = "एक सेकंड।"
    EMERGENCY = "यह आपातकाल है। तुरंत 112 पर कॉल कीजिए। हम आपकी शिकायत अभी दर्ज कर रहे हैं।"
    WHICH_WRONG = (
        "क्या गलत है, जगह या शिकायत? जगह के लिए 1 दबाइए, शिकायत के लिए 2 दबाइए, रद्द करने के लिए 3 दबाइए।"
    )
    FIX_ISSUE = "ठीक है। आपकी समस्या क्या है? फिर से बताइए।"
    FIX_LOCATION = "ठीक है। यह समस्या कहाँ है? पास की कोई जानी-मानी जगह फिर से बताइए।"
    CONFIRM_KEYS = "अगर यह सही है, तो 1 दबाइए या हाँ बोलिए। "
    CHANGE = "बदलने के लिए 2 दबाइए।"
    CONFIRM_AGAIN = "सही है तो 1 दबाइए। "
    CALLBACK = "हमारा कर्मचारी 30 मिनट में आपको कॉल करेगा। "
    CANCELLED = "ठीक है, आपकी शिकायत दर्ज नहीं की गई है। धन्यवाद।"
    FAILED = (
        "माफ़ कीजिए, तकनीकी समस्या के कारण आपकी शिकायत दर्ज नहीं हो पाई। कृपया थोड़ी देर बाद फिर से कॉल करें।"
    )


# Why we're handing over, said before P.CALLBACK.
CALLBACK_INTRO = {
    CallbackReason.NOT_UNDERSTOOD: "माफ़ कीजिए, मैं आपकी पूरी बात समझ नहीं पाया। ",
    CallbackReason.SILENCE: "माफ़ कीजिए, मुझे आपकी आवाज़ नहीं आ रही है। ",
    CallbackReason.CORRECTIONS: "माफ़ कीजिए, मैं आपकी शिकायत ठीक से दर्ज नहीं कर पाया। ",
    CallbackReason.SYSTEM_ERROR: "माफ़ कीजिए, अभी हमारे सिस्टम में दिक्कत है। ",
    CallbackReason.TOO_LONG: "माफ़ कीजिए, कॉल बहुत लंबी हो गई है। ",
}

CATEGORY_HI = {
    Category.POTHOLE: "सड़क में गड्ढा",
    Category.WATER: "पानी की समस्या",
    Category.GARBAGE: "कचरा",
    Category.STREETLIGHT: "स्ट्रीट लाइट खराब",
    Category.DRAIN: "नाली की समस्या",
    Category.OTHER: "अन्य समस्या",
}
# Routing departments (core_api routing SEED) as the caller should hear them.
DEPARTMENT_HI = {
    "Roads": "सड़क विभाग",
    "Water Supply (BWSSB)": "जल आपूर्ति विभाग",
    "Solid Waste Management": "कचरा प्रबंधन विभाग",
    "Electrical": "बिजली विभाग",
    "Storm Water Drains": "नाला विभाग",
    "Grievance Cell": "शिकायत विभाग",
}
DIGITS_HI = ["शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ"]


def spell_ticket(number: str) -> str:
    """ "AS-1005" -> "ए एस, एक शून्य शून्य पाँच": digit by digit, so it can be written down."""
    digits = " ".join(DIGITS_HI[int(c)] for c in number if c.isdigit())
    return f"ए एस, {digits}"


def within_words(deadline: datetime | None, now: datetime) -> str | None:
    """ "2 दिन के अंदर" / "36 घंटे के अंदर"; None when there's no deadline or it has passed."""
    if deadline is None:
        return None
    hours = math.ceil((deadline - now).total_seconds() / 3600)
    if hours <= 0:
        return None
    if hours <= 48 and hours % 24:
        return f"{hours} घंटे के अंदर"
    return f"{round(hours / 24)} दिन के अंदर"


def routing_text(department: str, deadline: datetime | None, now: datetime) -> str:
    if not department:
        return ""
    text = f"यह शिकायत {DEPARTMENT_HI.get(department, department)} को भेजी गई है। "
    if within := within_words(deadline, now):
        text += f"इसे {within} हल किया जाना है। "
    return text


def filed_text(created: ComplaintCreated, now: datetime | None = None) -> str:
    """Ticket number (twice), how many people reported it, the department and the deadline."""
    now = now or datetime.now(UTC)
    spoken = spell_ticket(created.ticket_number)
    if created.is_duplicate:
        head = (
            "यह समस्या पहले से दर्ज है, और आपकी शिकायत उसमें जोड़ दी गई है। "
            f"अब तक {created.reporter_count} लोगों ने इसकी शिकायत की है। "
        )
    else:
        head = "आपकी शिकायत दर्ज हो गई है। "
    route = routing_text(created.department, created.deadline_at, now)
    return f"{head}{route}आपका टिकट नंबर है: {spoken}। फिर से: {spoken}। धन्यवाद।"


def emergency_filed_text(created: ComplaintCreated) -> str:
    spoken = spell_ticket(created.ticket_number)
    return (
        f"आपकी आपातकालीन शिकायत दर्ज हो गई है। टिकट नंबर है: {spoken}। "
        "अगर किसी की जान को खतरा है, तो अभी 112 पर कॉल कीजिए। धन्यवाद।"
    )


def callback_text(reason: CallbackReason, ticket_number: str | None = None) -> str:
    text = CALLBACK_INTRO[reason]
    if ticket_number:
        text += f"आपकी बात रिकॉर्ड हो गई है, टिकट नंबर है: {spell_ticket(ticket_number)}। "
    return text + P.CALLBACK + "धन्यवाद।"


# ---------------------------------------------------------------- yes / no from speech
_NO = {
    "नहीं", "नही", "ना", "नो", "गलत", "मत",
    "nahi", "nahin", "nai", "na", "no", "nope", "galat", "mat", "wrong",
}  # fmt: skip
_YES = {
    "हाँ", "हां", "हा", "हाँजी", "हांजी", "जी", "सही", "ठीक", "बिल्कुल", "ओके", "यस", "हम्म",
    "haan", "han", "ha", "haanji", "ji", "sahi", "theek", "thik", "bilkul", "ok", "okay", "yes",
}  # fmt: skip
_CANCEL = {"रद्द", "कैंसिल", "कैंसल", "cancel", "radd"}
_DONT_KNOW = ("पता नहीं", "पता नही", "मालूम नहीं", "pata nahi", "pata nahin", "maloom nahi",
              "malum nahi", "don't know", "dont know")  # fmt: skip
_PLACE_WORDS = ("जगह", "जगा", "लोकेशन", "पता गलत", "jagah", "jaga", "place", "location")
_ISSUE_WORDS = ("शिकायत", "समस्या", "प्रॉब्लम", "shikayat", "samasya", "problem", "complaint")
_DIGIT_WORDS = {
    "1": ("1", "एक", "ek"),
    "2": ("2", "दो", "do"),
    "3": ("3", "तीन", "teen"),
    "4": ("4", "चार", "char", "chaar"),
    "5": ("5", "पाँच", "पांच", "panch", "paanch"),
    "6": ("6", "छह", "छः", "छे", "chhah", "chhe"),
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


def which_wrong(text: str) -> str | None:
    """ "place" / "issue" for "जगह गलत है" / "शिकायत गलत है"; None when unclear."""
    folded = text.casefold()
    place = any(w in folded for w in _PLACE_WORDS)
    issue = any(w in folded for w in _ISSUE_WORDS)
    if place != issue:
        return "place" if place else "issue"
    return None


# ---------------------------------------------------------------- the machine
@dataclass
class Draft:
    category: Category | None = None
    injury: bool | None = None
    emergency: bool = False
    landmark_text: str | None = None  # the caller's words for the place
    landmark: LandmarkMatch | None = None  # the resolved place, if any
    summary_en: str = ""
    transcripts: list[str] = field(default_factory=list)


@dataclass
class Dialogue:
    max_misses: int = 4  # not understood, in total, before the human fallback
    max_turns: int = 12  # caller utterances, before the human fallback
    stage: Stage = Stage.ISSUE
    draft: Draft = field(default_factory=Draft)
    choices: list[LandmarkMatch] = field(default_factory=list)
    silences: int = 0  # in a row, at this question
    misses: int = 0
    issue_misses: int = 0  # misses at "what is the problem": the second opens the keypad menu
    turns: int = 0
    corrections: int = 0  # "the place / the complaint was wrong" so far
    callback: CallbackReason | None = None  # set when the human fallback started
    outcome: Outcome | None = None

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

    def place_query(self, text: str, understood: UnderstandResult | None) -> str | None:
        """The words to look up in the landmark list, if this utterance may name a place."""
        if self.stage == Stage.PICK_PLACE:
            return text
        if self.stage in (Stage.ISSUE, Stage.LOCATION, Stage.INJURY):
            if understood is not None and understood.landmark_text:
                return understood.landmark_text
            if self.stage == Stage.LOCATION:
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
            "stage": self.stage.value,
            "turns": self.turns,
            "misses": self.misses,
            "silences": self.silences,
            "corrections": self.corrections,
            "callback": self.callback.value if self.callback else None,
            "outcome": self.outcome.value if self.outcome else None,
            "draft": {**d, "category": d["category"].value if d["category"] else None},
        }

    # -- events
    def start(self) -> list[Action]:
        return [Say("greeting", P.GREETING)]

    def on_utterance(
        self,
        text: str,
        understood: UnderstandResult | None = None,
        matches: list[LandmarkMatch] | None = None,
    ) -> list[Action]:
        text = " ".join(text.split())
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
        return self._absorb(text, understood, matches)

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
        if self.stage == Stage.CONFIRM:
            return self._submit() if digit == "1" else self._decline() if digit == "2" else []
        if self.stage == Stage.WHICH_WRONG:
            if digit == "3":
                return self._cancel()
            part = {"1": "place", "2": "issue"}.get(digit)
            return self._fix(part) if part else []
        if self.stage == Stage.CATEGORY_MENU and digit.isdigit() and 1 <= int(digit) <= len(MENU):
            self.draft.category = MENU[int(digit) - 1]
            return self._next()
        if self.stage == Stage.INJURY and digit in ("1", "2"):
            self.draft.injury = digit == "1"
            return self._next()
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
        if self.silences < 2:
            return [Say("not_heard", P.NOT_HEARD + self._question())]
        return self._human(CallbackReason.SILENCE)

    def on_timeout(self) -> list[Action]:
        """The call went on too long: hand it to a person."""
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return self._human(CallbackReason.TOO_LONG)

    def on_submitted(self, created: ComplaintCreated, now: datetime | None = None) -> list[Action]:
        if self.callback is not None:
            text = callback_text(self.callback, created.ticket_number)
            return self._end(Outcome.HUMAN_FALLBACK, text, key="callback_filed")
        if self.draft.emergency:
            return self._end(Outcome.EMERGENCY, emergency_filed_text(created), key="filed")
        return self._end(Outcome.FILED, filed_text(created, now), key="filed")

    def on_submit_failed(self) -> list[Action]:
        return self._end(Outcome.FAILED, P.FAILED)

    def on_callback_logged(self) -> list[Action]:
        assert self.callback is not None
        return self._end(Outcome.CALLBACK, callback_text(self.callback), key="callback")

    def complaint(self, session_id: str, caller: str, submit: Submit) -> CreateComplaint:
        d = self.draft
        return CreateComplaint(
            session_id=session_id,
            caller_phone=caller,
            transcript=" / ".join(d.transcripts),
            category=d.category or Category.OTHER,
            lang="hi-IN",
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
        self, text: str, understood: UnderstandResult, matches: list[LandmarkMatch]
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
        if self._take_place(text, understood, matches):
            learned = True
        if not learned:
            return self._missed()
        return self._next()

    def _take_place(
        self, text: str, understood: UnderstandResult | None, matches: list[LandmarkMatch]
    ) -> bool:
        d = self.draft
        named = understood.landmark_text if understood is not None else None
        place = named or (text if self.stage == Stage.LOCATION else None)
        if not place:
            return False
        d.landmark_text, d.landmark = place, None
        if len(matches) == 1:
            d.landmark = matches[0]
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
        self.stage = Stage.SUBMITTING
        return [Say("emergency", P.EMERGENCY), Submit(needs_review=False)]

    def _choose(self, match: LandmarkMatch) -> list[Action]:
        self.draft.landmark, self.choices = match, []
        return self._next()

    def _next(self) -> list[Action]:
        """Ask for the first thing still missing, or read the complaint back."""
        d = self.draft
        self.silences = 0
        if d.category is None:
            if self.stage == Stage.CATEGORY_MENU:
                return [Say("category_menu", P.CATEGORY_MENU)]
            self.stage = Stage.ISSUE
            return [Say("ask_issue", P.ASK_ISSUE)]
        if self.choices:
            self.stage = Stage.PICK_PLACE
            return [Say("pick_place", self._choices_text())]
        if d.landmark is None and d.landmark_text is None:
            self.stage = Stage.LOCATION
            return [Say("ask_location", P.ASK_LOCATION)]
        if d.category in INJURY_RELEVANT and d.injury is None:
            self.stage = Stage.INJURY
            return [Say("ask_injury", P.ASK_INJURY)]
        self.stage = Stage.CONFIRM
        return [Say("confirm", self._readback())]

    def _question(self) -> str:
        """The current question again (after silence or a miss)."""
        return {
            Stage.ISSUE: P.ASK_ISSUE,
            Stage.CATEGORY_MENU: P.CATEGORY_MENU,
            Stage.LOCATION: P.ASK_LOCATION,
            Stage.INJURY: P.ASK_INJURY,
            Stage.PICK_PLACE: self._choices_text(),
            Stage.CONFIRM: self._readback(),
            Stage.WHICH_WRONG: P.WHICH_WRONG,
        }.get(self.stage, P.ASK_ISSUE)

    def _missed(self) -> list[Action]:
        self.misses += 1
        if self.misses >= self.max_misses:
            return self._human(CallbackReason.NOT_UNDERSTOOD)
        if self.stage == Stage.CONFIRM:  # a short reminder, not the whole read-back again
            return [Say("confirm_again", P.NOT_UNDERSTOOD + P.CONFIRM_AGAIN + P.CHANGE)]
        if self.stage == Stage.ISSUE:
            self.issue_misses += 1
            if self.issue_misses >= ISSUE_MISSES_BEFORE_MENU:
                self.stage = Stage.CATEGORY_MENU
                return [Say("category_menu", P.NOT_UNDERSTOOD + P.CATEGORY_MENU)]
        return [Say("not_understood", P.NOT_UNDERSTOOD + self._question())]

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
        return [Say("which_wrong", P.WHICH_WRONG)]

    def _fix(self, part: str) -> list[Action]:
        """Forget only the wrong part and ask for it again."""
        d = self.draft
        self.corrections += 1
        self.misses = self.issue_misses = self.silences = 0
        self.choices = []
        if part == "place":
            d.landmark_text, d.landmark = None, None
            self.stage = Stage.LOCATION
            return [Say("fix_location", P.FIX_LOCATION)]
        d.category, d.summary_en, d.injury = None, "", None
        self.stage = Stage.ISSUE
        return [Say("fix_issue", P.FIX_ISSUE)]

    def _cancel(self) -> list[Action]:
        return self._end(Outcome.CANCELLED, P.CANCELLED, key="cancelled")

    def _end(self, outcome: Outcome, text: str, key: str | None = None) -> list[Action]:
        self.stage, self.outcome = Stage.DONE, outcome
        return [Say(key or outcome.value, text), Hangup(outcome)]

    def _place_words(self) -> str:
        d = self.draft
        if d.landmark is not None:
            return (
                f"{d.landmark.name} इलाके में"
                if d.landmark.kind == "area"
                else (f"{d.landmark.name} के पास")
            )
        return f"जगह: {d.landmark_text}" if d.landmark_text else "जगह नहीं बताई गई"

    def _readback(self) -> str:
        d = self.draft
        parts = [f"मैंने आपकी शिकायत ऐसे समझी है: {CATEGORY_HI[d.category or Category.OTHER]}, "]
        parts.append(f"{self._place_words()}। ")
        if d.injury:
            parts.append("किसी को चोट लगी है। ")
        return "".join(parts) + P.CONFIRM_KEYS + P.CHANGE

    def _choices_text(self) -> str:
        options = " ".join(
            f"{m.name} के लिए {i} दबाइए।" for i, m in enumerate(self.choices, start=1)
        )
        return f"आप कौन सी जगह की बात कर रहे हैं? {options} इनमें से कोई नहीं, तो 0 दबाइए।"
