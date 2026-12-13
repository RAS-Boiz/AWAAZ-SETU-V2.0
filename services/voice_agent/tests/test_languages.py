"""Calls in Kannada, Hindi, English, Tamil and Telugu."""

import string
from datetime import UTC, datetime, timedelta

import pytest

from awaaz_contracts.models import (
    CallbackReason,
    Category,
    ComplaintCreated,
    LandmarkMatch,
    UnderstandResult,
    VerifyContext,
    VerifyResponse,
)
from voice_agent.dialogue import (
    Answer,
    Dialogue,
    Say,
    Stage,
    Submit,
    callback_text,
    chosen_language,
    filed_text,
    spell_ticket,
    yes_no,
)
from voice_agent.lang import LANGUAGE_MENU, LANGUAGES, PROMPTS, supported, text_language
from voice_agent.verify import VerifyDialogue, opening

SONY = LandmarkMatch(
    landmark_id=9, name="Sony World Signal", kind="landmark", ward_id="w", lat=12.9, lng=77.6,
    score=1.0,
)  # fmt: skip


def U(category: Category | None = None, landmark: str | None = None) -> UnderstandResult:
    return UnderstandResult(
        category=category,
        injury=None,
        emergency=False,
        landmark_text=landmark,
        summary_en="s",
        confidence=0.9,
        method="keywords",
        missing_fields=[],
    )


def test_every_language_has_every_line():
    for lang, p in PROMPTS.items():
        assert len(p.digits) == 10, lang
        assert set(p.categories) == set(Category), lang
        assert set(p.callback_intro) == set(CallbackReason), lang
        assert len(p.departments) == 6, lang
        for name, value in vars(p).items():
            if isinstance(value, str):  # every template fills without a stray placeholder
                fields = {f for _, f, _, _ in string.Formatter().parse(value) if f}
                value.format(**dict.fromkeys(fields, "x"))
                assert value.strip(), (lang, name)


def test_language_menu_then_a_key_switches_everything():
    d = Dialogue(choose_language=True)
    menu = d.start()
    assert d.stage == Stage.LANGUAGE
    assert [(a.lang, a.text) for a in menu if isinstance(a, Say)] == [
        (lang, text) for lang, text in LANGUAGE_MENU
    ]
    assert [a.lang for a in menu] == list(LANGUAGES)  # Kannada 1 ... Telugu 5

    [greeting] = d.on_digit("1")
    assert d.lang == "kn-IN" and d.stage == Stage.ISSUE
    assert isinstance(greeting, Say) and greeting.text == PROMPTS["kn-IN"].GREETING

    [check] = d.on_utterance(
        "water not coming near Sony World signal", U(Category.WATER, "Sony"), [SONY]
    )
    assert isinstance(check, Say) and "Sony World Signal ಹತ್ತಿರ ಇದೆಯೇ?" in check.text
    [readback] = d.on_utterance("houdu")  # yes, in Kannada
    assert isinstance(readback, Say) and readback.lang is None  # the call's language
    assert "ನೀರಿನ ಸಮಸ್ಯೆ" in readback.text and "Sony World Signal ಹತ್ತಿರ" in readback.text
    [submit] = d.on_digit("1")
    assert isinstance(submit, Submit)
    assert d.complaint("s1", "+91", submit).lang == "kn-IN"


@pytest.mark.parametrize(
    ("said", "detected", "lang"),
    [
        ("Tamil please", None, "ta-IN"),
        ("ಕನ್ನಡ", None, "kn-IN"),
        ("मुझे हिंदी में बात करनी है", None, "hi-IN"),
        ("three", None, "en-IN"),
        ("namaskara, nanna problem", "te-IN", "te-IN"),  # no name or number: what was heard
    ],
)
def test_the_language_can_be_said(said, detected, lang):
    d = Dialogue(choose_language=True)
    d.start()
    [greeting] = d.on_language(said, detected)
    assert d.lang == lang and greeting.text == PROMPTS[lang].GREETING


def test_no_choice_carries_on_in_hindi():
    d = Dialogue(choose_language=True)
    d.start()
    assert len(d.on_silence()) == len(LANGUAGE_MENU)  # the menu again
    [greeting] = d.on_silence()
    assert d.lang == "hi-IN" and greeting.text == PROMPTS["hi-IN"].GREETING

    d = Dialogue(choose_language=True)
    d.start()
    assert len(d.on_language("umm", "fr-FR")) == len(LANGUAGE_MENU)
    d.on_language("hmm")
    assert d.lang == "hi-IN" and d.stage == Stage.ISSUE


def test_chosen_language_needs_one_clear_answer():
    assert chosen_language("Kannada or Tamil") is None
    assert chosen_language("5") == "te-IN"
    assert chosen_language("nine") is None


def test_yes_and_no_in_every_language():
    for yes in ("yes it is correct", "ಹೌದು", "ஆமாம்", "అవును", "हाँ"):
        assert yes_no(yes) is True, yes
    for no in ("no it is wrong", "ಇಲ್ಲ", "இல்லை", "కాదు", "नहीं"):
        assert yes_no(no) is False, no


def test_filed_text_and_ticket_number_in_each_language():
    created = ComplaintCreated(
        complaint_id="00000000-0000-0000-0000-000000000001",
        ticket_id="00000000-0000-0000-0000-000000000002",
        ticket_number="AS-1012",
        department="Roads",
        deadline_at=datetime(2026, 12, 14, tzinfo=UTC),
    )
    now = datetime(2026, 12, 12, tzinfo=UTC)
    assert spell_ticket("AS-1012", "kn-IN") == "ಎ ಎಸ್, ಒಂದು ಸೊನ್ನೆ ಒಂದು ಎರಡು"
    assert "ರಸ್ತೆ ವಿಭಾಗಕ್ಕೆ" in filed_text(created, now, "kn-IN")
    english = filed_text(created, now, "en-IN")
    assert "sent to the Roads Department" in english and "within 2 days" in english
    assert "A S, one zero one two" in english
    assert "சாலைத் துறைக்கு" in filed_text(created, now, "ta-IN")
    assert "రోడ్ల విభాగం" in filed_text(created, now, "te-IN")
    hours = created.model_copy(update={"deadline_at": now + timedelta(hours=36)})
    assert "36 ಗಂಟೆಗಳೊಳಗೆ" in filed_text(hours, now, "kn-IN")
    assert callback_text(CallbackReason.SILENCE, lang="ta-IN").endswith("நன்றி.")


def test_speech_to_text_returns_english_for_kannada_tamil_telugu():
    assert supported("kn") == "kn-IN" and supported("fr-FR") is None
    assert [text_language(lang) for lang in LANGUAGES] == [
        "en-IN", "hi-IN", "en-IN", "en-IN", "en-IN",
    ]  # fmt: skip


def test_verify_call_in_the_citizens_language():
    ctx = VerifyContext(
        notification_id="00000000-0000-0000-0000-0000000000aa",
        ticket_number="AS-1012",
        department="Solid Waste Management",
        lang="ta-IN",
        intro="வணக்கம். {department} தகவலின்படி, டிக்கெட் எண் {ticket}, தீர்க்கப்பட்டுள்ளது.",
        question="பிரச்சனை சரியாகிவிட்டதா?",
    )
    assert "திடக்கழிவு மேலாண்மைத் துறை" in opening(ctx)
    assert "ஏ எஸ், ஒன்று பூஜ்ஜியம் ஒன்று இரண்டு" in opening(ctx)

    d = VerifyDialogue(context=ctx)
    d.start()
    assert d.lang == "ta-IN"
    [again] = d.on_utterance("hmm")
    assert again.text.startswith(PROMPTS["ta-IN"].v_repeat)
    [answer] = d.on_utterance("ஆமாம்")
    assert answer == Answer(VerifyResponse.CONFIRMED)
    said, _ = d.on_answer_saved(VerifyResponse.CONFIRMED)
    assert said.text == PROMPTS["ta-IN"].v_thanks_fixed


def test_verify_call_in_an_unknown_language_is_hindi():
    ctx = VerifyContext(
        notification_id="00000000-0000-0000-0000-0000000000aa",
        ticket_number="AS-1",
        department="",
        lang="mr-IN",
        intro="{department} {ticket}",
        question="?",
    )
    d = VerifyDialogue(context=ctx)
    d.start()
    assert d.lang == "hi-IN" and "विभाग" in opening(ctx)
