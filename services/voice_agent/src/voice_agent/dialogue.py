"""The phone conversation as a pure state machine: no I/O, so every path is unit-tested.

The runner (app.py) does the I/O. It transcribes what the caller said, asks the Core API to
understand it (/understand) and to find the place (/geo/resolve), and feeds the results here.
The machine answers with actions: say something, file the complaint, or hang up.

    problem -> place -> (which place? keypad) -> injury? -> read-back -> 1 = file / 2 = change

Safety rules:
- Nothing is filed without an explicit yes (keypad 1 or a spoken "haan") to a read-back.
- Silence never files anything and never counts as a yes.
- Emergencies (fire, live wire, ...) are told to call 112 first; the complaint continues so
  the department still hears about it, as a critical ticket.
- When the agent can't understand the caller, it offers to file what it has for an officer
  to review against the recording (needs_review), again only on keypad 1.
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from awaaz_contracts.models import Category, CreateComplaint, LandmarkMatch, UnderstandResult

# Categories where the department needs to know whether someone was hurt (same as /understand).
INJURY_RELEVANT = {Category.POTHOLE, Category.DRAIN, Category.GARBAGE}
CATEGORY_CONFIDENCE = 0.6  # /understand caps very short sentences at 0.5: ask again instead
MAX_CHOICES = 3


class Stage(StrEnum):
    ISSUE = "issue"  # what is the problem (the greeting asks for the problem and the place)
    LOCATION = "location"
    PICK_PLACE = "pick_place"  # several landmarks matched: keypad 1/2/3
    INJURY = "injury"
    CONFIRM = "confirm"
    FALLBACK = "fallback"  # couldn't understand: file what we have for review?
    SUBMITTING = "submitting"
    DONE = "done"


class Outcome(StrEnum):
    FILED = "filed"
    FILED_FOR_REVIEW = "filed_for_review"
    CANCELLED = "cancelled"
    NO_ANSWER = "no_answer"  # the read-back got silence: nothing filed
    GAVE_UP = "gave_up"  # nothing usable heard: asked to call again
    FAILED = "failed"  # the Core API refused or was down


@dataclass(frozen=True)
class Say:
    key: str  # prompt name: for logs and to pick a recorded clip if speech synthesis fails
    text: str


@dataclass(frozen=True)
class Submit:
    needs_review: bool


@dataclass(frozen=True)
class Hangup:
    outcome: Outcome


Action = Say | Submit | Hangup


# ---------------------------------------------------------------- what the caller hears (hi-IN)
class P:
    GREETING = "नमस्ते, आवाज़ सेतु में आपका स्वागत है। कृपया अपनी समस्या बताइए, और बताइए कि वह कहाँ है।"
    ASK_ISSUE = "कृपया बताइए, क्या समस्या है? जैसे सड़क में गड्ढा, पानी, कचरा, स्ट्रीट लाइट या नाली।"
    ASK_LOCATION = "यह समस्या कहाँ है? पास की कोई जानी-मानी जगह बताइए, जैसे कोई सिग्नल, मंदिर या बस स्टॉप।"
    ASK_INJURY = (
        "क्या इस समस्या की वजह से किसी को चोट लगी है? "
        "हाँ के लिए 1 दबाइए, नहीं के लिए 2 दबाइए, या बोलकर बताइए।"
    )
    NOT_HEARD = "माफ़ कीजिए, मुझे आपकी आवाज़ नहीं आई। "
    NOT_UNDERSTOOD = "माफ़ कीजिए, मैं ठीक से समझ नहीं पाया। "
    EMERGENCY = (
        "यह आपातकाल लगता है। अगर किसी की जान को खतरा है, तो अभी फ़ोन रखकर 112 पर कॉल कीजिए। "
        "शिकायत दर्ज करने के लिए लाइन पर बने रहिए।"
    )
    CORRECTION = "ठीक है, फिर से बताइए। आपकी समस्या क्या है, और वह कहाँ है?"
    CONFIRM_KEYS = "अगर यह सही है, तो 1 दबाइए या हाँ बोलिए। "
    CHANGE = "बदलने के लिए 2 दबाइए।"
    CANCEL = "रद्द करने के लिए 2 दबाइए।"
    CONFIRM_AGAIN = "सही है तो 1 दबाइए। "
    FALLBACK_OFFER = (
        "माफ़ कीजिए, मैं आपकी पूरी बात समझ नहीं पाया। आपकी आवाज़ रिकॉर्ड हो गई है, "
        "और हमारे अधिकारी इसे सुनेंगे। शिकायत दर्ज करने के लिए 1 दबाइए, रद्द करने के लिए 2 दबाइए।"
    )
    CANCELLED = "ठीक है, आपकी शिकायत दर्ज नहीं की गई है। धन्यवाद।"
    NO_ANSWER = "आपका जवाब नहीं मिला, इसलिए शिकायत दर्ज नहीं की गई है। कृपया फिर से कॉल करें। धन्यवाद।"
    CALL_AGAIN = "माफ़ कीजिए, अभी मैं आपकी बात नहीं सुन पा रहा हूँ। कृपया थोड़ी देर बाद फिर से कॉल करें।"
    FAILED = (
        "माफ़ कीजिए, तकनीकी समस्या के कारण आपकी शिकायत दर्ज नहीं हो पाई। कृपया थोड़ी देर बाद फिर से कॉल करें।"
    )


CATEGORY_HI = {
    Category.POTHOLE: "सड़क में गड्ढा",
    Category.WATER: "पानी की समस्या",
    Category.GARBAGE: "कचरा",
    Category.STREETLIGHT: "स्ट्रीट लाइट खराब",
    Category.DRAIN: "नाली की समस्या",
    Category.OTHER: "अन्य समस्या",
}
DIGITS_HI = ["शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ"]


def spell_ticket(number: str) -> str:
    """ "AS-1005" -> "ए एस, एक शून्य शून्य पाँच": digit by digit, so it can be written down."""
    digits = " ".join(DIGITS_HI[int(c)] for c in number if c.isdigit())
    return f"ए एस, {digits}"


def filed_text(number: str, is_duplicate: bool, reporters: int) -> str:
    spoken = spell_ticket(number)
    if is_duplicate:
        return (
            f"यह समस्या पहले से दर्ज है, और आपकी शिकायत उसमें जोड़ दी गई है। "
            f"अब तक {reporters} लोगों ने इसकी शिकायत की है। "
            f"आपका टिकट नंबर है: {spoken}। फिर से: {spoken}। धन्यवाद।"
        )
    return f"आपकी शिकायत दर्ज हो गई है। आपका टिकट नंबर है: {spoken}। फिर से: {spoken}। धन्यवाद।"


# ---------------------------------------------------------------- yes / no from speech
_NO = {
    "नहीं", "नही", "ना", "नो", "गलत", "मत", "रद्द", "कैंसिल",
    "nahi", "nahin", "nai", "na", "no", "nope", "galat", "mat", "cancel", "wrong",
}  # fmt: skip
_YES = {
    "हाँ", "हां", "हा", "हाँजी", "हांजी", "जी", "सही", "ठीक", "बिल्कुल", "ओके", "यस", "हम्म",
    "haan", "han", "ha", "haanji", "ji", "sahi", "theek", "thik", "bilkul", "ok", "okay", "yes",
}  # fmt: skip
_DONT_KNOW = ("पता नहीं", "पता नही", "मालूम नहीं", "pata nahi", "pata nahin", "maloom nahi",
              "malum nahi", "don't know", "dont know")  # fmt: skip


def yes_no(text: str) -> bool | None:
    """True / False for a clear spoken yes / no; None when it's neither. "No" wins ("सही नहीं")."""
    folded = text.casefold()
    if any(p in folded for p in _DONT_KNOW):
        return None  # "पता नहीं" is "I don't know", not "no"
    words = set(re.sub(r"[।|,.!?\"']", " ", folded).split())
    if words & _NO or "बदल" in folded or "badal" in folded:  # "change it"
        return False
    if words & _YES:
        return True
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
    max_misses: int = 3  # not understood, in total, before the fallback offer
    max_turns: int = 12  # caller utterances, before the fallback offer
    stage: Stage = Stage.ISSUE
    draft: Draft = field(default_factory=Draft)
    choices: list[LandmarkMatch] = field(default_factory=list)
    silences: int = 0  # in a row, at this question
    misses: int = 0
    turns: int = 0
    corrected: bool = False  # the caller already said "2 / change" once
    emergency_warned: bool = False
    outcome: Outcome | None = None
    stage_before_submit: Stage | None = None

    # -- what the runner asks before feeding an utterance
    def needs_understanding(self) -> bool:
        return self.stage in (Stage.ISSUE, Stage.LOCATION, Stage.INJURY)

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
        if self.stage in (Stage.ISSUE, Stage.LOCATION):
            if understood is not None and understood.landmark_text:
                return understood.landmark_text
            if self.stage == Stage.LOCATION:
                return text
        return None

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
        if self.turns > self.max_turns and self.stage not in (Stage.CONFIRM, Stage.FALLBACK):
            return self._fallback()

        if self.stage in (Stage.CONFIRM, Stage.FALLBACK):
            answer = yes_no(text)
            if answer is True:
                return self._submit()
            if answer is False:
                return self._decline()
            return self._missed()

        if self.stage == Stage.PICK_PLACE:
            chosen = next(
                (m for m in matches or [] for c in self.choices if m.landmark_id == c.landmark_id),
                None,
            )
            if chosen is None:
                return self._missed()
            return self._choose(chosen)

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
            return self._missed()  # /understand was down: ask again
        return self._absorb(text, understood, matches or [])

    def on_digit(self, digit: str) -> list[Action]:
        self.silences = 0
        if self.stage == Stage.CONFIRM:
            return self._submit() if digit == "1" else self._decline() if digit == "2" else []
        if self.stage == Stage.FALLBACK:
            return self._submit() if digit == "1" else self._decline() if digit == "2" else []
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
        if self.stage == Stage.CONFIRM:
            return self._end(Outcome.NO_ANSWER, P.NO_ANSWER)
        if self.stage == Stage.FALLBACK:
            return self._end(Outcome.GAVE_UP, P.CALL_AGAIN)
        return self._fallback()

    def on_timeout(self) -> list[Action]:
        """The call went on too long: wind it up without filing."""
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return self._end(Outcome.GAVE_UP, P.CALL_AGAIN)

    def on_submitted(self, ticket_number: str, is_duplicate: bool, reporters: int) -> list[Action]:
        outcome = (
            Outcome.FILED_FOR_REVIEW
            if self.stage_before_submit == Stage.FALLBACK
            else (Outcome.FILED)
        )
        return self._end(outcome, filed_text(ticket_number, is_duplicate, reporters), key="filed")

    def on_submit_failed(self) -> list[Action]:
        return self._end(Outcome.FAILED, P.FAILED)

    def complaint(self, session_id: str, caller: str, needs_review: bool) -> CreateComplaint:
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
            needs_review=needs_review,
        )

    # -- internals
    def _absorb(
        self, text: str, understood: UnderstandResult, matches: list[LandmarkMatch]
    ) -> list[Action]:
        d = self.draft
        learned = False
        prefix: list[Action] = []
        if understood.emergency:
            d.emergency = learned = True
            if not self.emergency_warned:
                self.emergency_warned = True
                prefix.append(Say("emergency", P.EMERGENCY))
            if understood.category is None and d.category is None:
                d.category = Category.OTHER  # don't quiz them about the kind of danger
            d.summary_en = understood.summary_en or d.summary_en
        sure = understood.confidence >= CATEGORY_CONFIDENCE
        if (
            understood.category is not None
            and sure
            and (d.category is None or self.stage == Stage.ISSUE)
        ):
            d.category, learned = understood.category, True
            d.summary_en = understood.summary_en or d.summary_en
        if understood.injury is not None and d.injury is None:
            d.injury, learned = understood.injury, True
        place = understood.landmark_text or (text if self.stage == Stage.LOCATION else None)
        if place:
            d.landmark_text, d.landmark, learned = place, None, True
            if len(matches) == 1:
                d.landmark = matches[0]
            elif len(matches) > 1:
                self.choices = matches[:MAX_CHOICES]
        if not learned and not prefix:
            return self._missed()
        return prefix + self._next()

    def _choose(self, match: LandmarkMatch) -> list[Action]:
        self.draft.landmark, self.choices = match, []
        return self._next()

    def _next(self) -> list[Action]:
        """Ask for the first thing still missing, or read the complaint back."""
        d = self.draft
        if d.category is None:
            self.stage = Stage.ISSUE
            return [Say("ask_issue", P.ASK_ISSUE)]
        if self.choices:
            self.stage = Stage.PICK_PLACE
            return [Say("pick_place", self._choices_text())]
        if d.landmark is None and d.landmark_text is None:
            self.stage = Stage.LOCATION
            return [Say("ask_location", P.ASK_LOCATION)]
        if d.category in INJURY_RELEVANT and d.injury is None and not d.emergency:
            self.stage = Stage.INJURY
            return [Say("ask_injury", P.ASK_INJURY)]
        self.stage = Stage.CONFIRM
        self.silences = 0
        return [Say("confirm", self._readback())]

    def _question(self) -> str:
        """The current question again (after silence or a miss)."""
        return {
            Stage.ISSUE: P.ASK_ISSUE,
            Stage.LOCATION: P.ASK_LOCATION,
            Stage.INJURY: P.ASK_INJURY,
            Stage.PICK_PLACE: self._choices_text(),
            Stage.CONFIRM: self._readback(),
            Stage.FALLBACK: P.FALLBACK_OFFER,
        }.get(self.stage, P.ASK_ISSUE)

    def _missed(self) -> list[Action]:
        self.misses += 1
        if self.stage == Stage.CONFIRM:  # a short reminder, not the whole read-back again
            return [Say("confirm_again", P.NOT_UNDERSTOOD + P.CONFIRM_AGAIN + self._two())]
        if self.misses >= self.max_misses and self.stage != Stage.FALLBACK:
            return self._fallback()
        return [Say("not_understood", P.NOT_UNDERSTOOD + self._question())]

    def _fallback(self) -> list[Action]:
        if not self.draft.transcripts:
            return self._end(Outcome.GAVE_UP, P.CALL_AGAIN)
        self.stage, self.silences = Stage.FALLBACK, 0
        return [Say("fallback_offer", P.FALLBACK_OFFER)]

    def _submit(self) -> list[Action]:
        self.stage_before_submit = self.stage
        needs_review = self.stage == Stage.FALLBACK
        self.stage = Stage.SUBMITTING
        return [Submit(needs_review=needs_review)]

    def _decline(self) -> list[Action]:
        if self.stage == Stage.CONFIRM and not self.corrected:
            self.corrected = True  # start again once, keeping nothing but the transcripts
            keep = self.draft.transcripts
            self.draft = Draft(transcripts=keep, emergency=self.draft.emergency)
            self.choices, self.misses, self.stage = [], 0, Stage.ISSUE
            return [Say("correction", P.CORRECTION)]
        return self._end(Outcome.CANCELLED, P.CANCELLED, key="cancelled")

    def _end(self, outcome: Outcome, text: str, key: str | None = None) -> list[Action]:
        self.stage, self.outcome = Stage.DONE, outcome
        return [Say(key or outcome.value, text), Hangup(outcome)]

    def _two(self) -> str:
        return P.CANCEL if self.corrected else P.CHANGE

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
        if d.emergency:
            parts.append("यह आपातकालीन शिकायत है। ")
        if d.injury:
            parts.append("किसी को चोट लगी है। ")
        return "".join(parts) + P.CONFIRM_KEYS + self._two()

    def _choices_text(self) -> str:
        options = " ".join(
            f"{m.name} के लिए {i} दबाइए।" for i, m in enumerate(self.choices, start=1)
        )
        return f"आप कौन सी जगह की बात कर रहे हैं? {options} इनमें से कोई नहीं, तो 0 दबाइए।"
