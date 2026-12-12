"""Verify calls: after an officer resolves a ticket, we call each citizen who reported it.

"<who we are and what was resolved> ... is it really fixed? press 1 or say yes; press 2 or say
no." One answer is all we need; two misses end the call politely and the Core API calls again
later. Same runner interface as the intake Dialogue, so app.py drives both the same way.
"""

from dataclasses import dataclass

from awaaz_contracts.models import LandmarkMatch, UnderstandResult, VerifyContext, VerifyResponse
from voice_agent.dialogue import (
    DEPARTMENT_HI,
    Action,
    Answer,
    Dialogue,
    Outcome,
    Say,
    Stage,
    spell_ticket,
    spoken_digit,
    yes_no,
)


class VP:
    """What a verify call says (hi-IN). The opening comes from message_templates."""

    REPEAT = "माफ़ कीजिए, मैं समझ नहीं पाया। "
    NOT_HEARD = "माफ़ कीजिए, मुझे आपकी आवाज़ सुनाई नहीं दी। "
    THANKS_FIXED = "धन्यवाद, आपकी पुष्टि दर्ज हो गई है। नमस्ते।"
    THANKS_NOT_FIXED = (
        "धन्यवाद, यह बताने के लिए। आपकी शिकायत फिर से खोल दी गई है, "
        "और अधिकारी को इसकी सूचना दे दी गई है। नमस्ते।"
    )
    LATER = "कोई बात नहीं, हम आपको बाद में फिर से कॉल करेंगे। नमस्ते।"
    ERROR = "माफ़ कीजिए, अभी आपका जवाब दर्ज नहीं हो पाया। हम आपको बाद में फिर से कॉल करेंगे। नमस्ते।"


def opening(ctx: VerifyContext) -> str:
    department = DEPARTMENT_HI.get(ctx.department, ctx.department or "विभाग")
    intro = ctx.intro.replace("{ticket}", spell_ticket(ctx.ticket_number)).replace(
        "{department}", department
    )
    return f"{intro} {ctx.question}"


@dataclass
class VerifyDialogue(Dialogue):
    context: VerifyContext | None = None
    max_misses: int = 2

    def needs_understanding(self) -> bool:
        return False  # yes/no and 1/2 need no /understand

    def place_query(self, text: str, understood: UnderstandResult | None) -> str | None:
        return None

    def start(self) -> list[Action]:
        if self.context is None:  # the Core API didn't know this call
            return self._end(Outcome.FAILED, VP.ERROR, "verify_error")
        return [Say("verify_ask", opening(self.context))]

    def on_utterance(
        self,
        text: str,
        understood: UnderstandResult | None = None,
        matches: list[LandmarkMatch] | None = None,
    ) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        self.turns += 1
        self.draft.transcripts.append(text)
        answer = yes_no(text)
        if answer is None and (digit := spoken_digit(text)) in ("1", "2"):
            answer = digit == "1"
        if answer is None:
            return self._verify_miss(VP.REPEAT)
        return self._answer(answer)

    def on_digit(self, digit: str) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        if digit in ("1", "2"):
            return self._answer(digit == "1")
        return self._verify_miss(VP.REPEAT)

    def on_silence(self) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return self._verify_miss(VP.NOT_HEARD)

    def on_timeout(self) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return self._end(Outcome.NO_ANSWER, VP.LATER, "verify_later")

    def on_answer_saved(self, response: VerifyResponse) -> list[Action]:
        if response == VerifyResponse.CONFIRMED:
            return self._end(Outcome.CONFIRMED, VP.THANKS_FIXED, "verify_thanks")
        return self._end(Outcome.DISPUTED, VP.THANKS_NOT_FIXED, "verify_reopened")

    def on_answer_failed(self) -> list[Action]:
        return self._end(Outcome.FAILED, VP.ERROR, "verify_error")

    def _answer(self, fixed: bool) -> list[Action]:
        self.stage = Stage.SUBMITTING
        return [Answer(VerifyResponse.CONFIRMED if fixed else VerifyResponse.DISPUTED)]

    def _verify_miss(self, why: str) -> list[Action]:
        self.misses += 1
        if self.misses >= self.max_misses:
            return self._end(Outcome.NO_ANSWER, VP.LATER, "verify_later")
        assert self.context is not None
        return [Say("verify_repeat", why + self.context.question)]
