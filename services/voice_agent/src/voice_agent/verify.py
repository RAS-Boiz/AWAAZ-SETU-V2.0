"""Verify calls: after an officer resolves a ticket, we call each citizen who reported it.

"<who we are and what was resolved> ... is it really fixed? press 1 or say yes; press 2 or say
no." One answer is all we need; two misses end the call politely and the Core API calls again
later. Same runner interface as the intake Dialogue, so app.py drives both the same way.
"""

from dataclasses import dataclass

from awaaz_contracts.models import (
    LandmarkMatch,
    PlacePoint,
    UnderstandResult,
    VerifyContext,
    VerifyResponse,
)
from voice_agent.dialogue import (
    MAX_LINE_CHECKS,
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
from voice_agent.lang import HI, HINDI, line_check_text, prompts, supported, unclear_text


class VP:
    """What a verify call says in Hindi (lang.py has every language). The opening comes
    from message_templates, in the citizen's language."""

    REPEAT = HI.v_repeat
    NOT_HEARD = HI.v_not_heard
    THANKS_FIXED = HI.v_thanks_fixed
    THANKS_NOT_FIXED = HI.v_thanks_not_fixed
    LATER = HI.v_later
    ERROR = HI.v_error


def opening(ctx: VerifyContext) -> str:
    lang = supported(ctx.lang) or HINDI
    p = prompts(lang)
    department = p.departments.get(ctx.department, ctx.department or p.v_department)
    intro = ctx.intro.replace("{ticket}", spell_ticket(ctx.ticket_number, lang)).replace(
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
            return self._end(Outcome.FAILED, self.p.v_error, "verify_error")
        self.lang = supported(self.context.lang) or HINDI
        return [Say("verify_ask", opening(self.context))]

    def on_utterance(
        self,
        text: str,
        understood: UnderstandResult | None = None,
        matches: list[LandmarkMatch] | None = None,
        place_ok: bool = True,
        point: PlacePoint | None = None,
    ) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        self.turns += 1
        self.draft.transcripts.append(text)
        answer = yes_no(text)
        if answer is None and (digit := spoken_digit(text)) in ("1", "2"):
            answer = digit == "1"
        if answer is None:
            return self._verify_miss(self.p.v_repeat)
        return self._answer(answer)

    def on_digit(self, digit: str) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        if digit in ("1", "2"):
            return self._answer(digit == "1")
        return self._verify_miss(self.p.v_repeat)

    def on_silence(self) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return self._verify_miss(self.p.v_not_heard)

    def on_timeout(self) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return self._end(Outcome.NO_ANSWER, self.p.v_later, "verify_later")

    def on_unclear(self) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        return self._verify_miss(unclear_text(self.lang))

    def on_line_check(self) -> list[Action]:
        if self.stage in (Stage.SUBMITTING, Stage.DONE):
            return []
        self.line_checks += 1
        if self.line_checks > MAX_LINE_CHECKS:
            return self.on_unclear()
        assert self.context is not None
        return [Say("verify_repeat", line_check_text(self.lang) + self.context.question)]

    def on_answer_saved(self, response: VerifyResponse) -> list[Action]:
        if response == VerifyResponse.CONFIRMED:
            return self._end(Outcome.CONFIRMED, self.p.v_thanks_fixed, "verify_thanks")
        return self._end(Outcome.DISPUTED, self.p.v_thanks_not_fixed, "verify_reopened")

    def on_answer_failed(self) -> list[Action]:
        return self._end(Outcome.FAILED, self.p.v_error, "verify_error")

    def _answer(self, fixed: bool) -> list[Action]:
        self.stage = Stage.SUBMITTING
        return [Answer(VerifyResponse.CONFIRMED if fixed else VerifyResponse.DISPUTED)]

    def _verify_miss(self, why: str) -> list[Action]:
        self.misses += 1
        if self.misses >= self.max_misses:
            return self._end(Outcome.NO_ANSWER, self.p.v_later, "verify_later")
        assert self.context is not None
        return [Say("verify_repeat", why + self.context.question)]
