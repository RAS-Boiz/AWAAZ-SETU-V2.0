"""Verify calls: 1/yes confirms, 2/no disputes, two misses end politely for a later retry."""

import uuid

import pytest

from awaaz_contracts.models import VerifyContext, VerifyResponse
from voice_agent.dialogue import Answer, Hangup, Outcome, Say, Stage
from voice_agent.verify import VP, VerifyDialogue, opening

CTX = VerifyContext(
    notification_id=uuid.uuid4(),
    ticket_number="AS-1012",
    department="Roads",
    lang="hi-IN",
    intro="टिकट नंबर {ticket}, {department} के अनुसार हल कर दी गई है।",
    question="क्या समस्या सच में ठीक हो गई है? हाँ के लिए 1 दबाइए।",
)


def d() -> VerifyDialogue:
    return VerifyDialogue(context=CTX)


def test_opening_fills_the_ticket_and_department_in_hindi():
    text = opening(CTX)
    assert "ए एस, एक शून्य एक दो" in text and "सड़क विभाग" in text and "1 दबाइए" in text
    [say] = d().start()
    assert isinstance(say, Say) and say.text == text


@pytest.mark.parametrize(
    ("event", "value", "expected"),
    [
        ("digit", "1", VerifyResponse.CONFIRMED),
        ("digit", "2", VerifyResponse.DISPUTED),
        ("speech", "हाँ, ठीक हो गया", VerifyResponse.CONFIRMED),
        ("speech", "नहीं, अभी भी गड्ढा है", VerifyResponse.DISPUTED),
        ("speech", "दो", VerifyResponse.DISPUTED),
    ],
)
def test_answers(event, value, expected):
    v = d()
    actions = v.on_digit(value) if event == "digit" else v.on_utterance(value)
    assert actions == [Answer(expected)] and v.stage == Stage.SUBMITTING
    assert v.on_digit("1") == []  # one answer per call


def test_thanks_and_hangs_up_after_the_answer_is_saved():
    v = d()
    v.on_digit("2")
    actions = v.on_answer_saved(VerifyResponse.DISPUTED)
    assert actions == [Say("verify_reopened", VP.THANKS_NOT_FIXED), Hangup(Outcome.DISPUTED)]


def test_two_misses_end_politely_without_an_answer():
    v = d()
    first = v.on_utterance("क्या?")
    assert isinstance(first[0], Say) and first[0].key == "verify_repeat"
    assert v.on_silence() == [Say("verify_later", VP.LATER), Hangup(Outcome.NO_ANSWER)]


def test_without_context_it_apologises_and_hangs_up():
    actions = VerifyDialogue().start()
    assert actions[-1] == Hangup(Outcome.FAILED)


def test_needs_no_understanding_service():
    v = d()
    assert v.needs_understanding() is False and v.place_query("x", None) is None


def test_a_noisy_line_on_a_verify_call_asks_again_then_ends_for_a_retry():
    from voice_agent.lang import line_check_text, unclear_text

    v = d()
    v.start()
    [say] = v.on_line_check()  # "Hello?": not a miss
    assert isinstance(say, Say) and say.text == line_check_text("hi-IN") + CTX.question
    [say] = v.on_unclear()
    assert isinstance(say, Say) and say.text == unclear_text("hi-IN") + CTX.question
    actions = v.on_unclear()  # two misses: ended politely, the Core API calls again later
    assert isinstance(actions[-1], Hangup) and v.outcome == Outcome.NO_ANSWER
