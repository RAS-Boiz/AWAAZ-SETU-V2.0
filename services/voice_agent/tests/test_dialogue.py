"""The conversation machine, path by path. No I/O: understanding and places are given."""

import pytest

from awaaz_contracts.models import Category, LandmarkMatch, UnderstandResult
from voice_agent.dialogue import (
    Dialogue,
    Hangup,
    Outcome,
    P,
    Say,
    Stage,
    Submit,
    filed_text,
    spell_ticket,
    yes_no,
)


def U(category=None, landmark=None, injury=None, emergency=False, confidence=0.9, **kw):
    return UnderstandResult(
        category=category,
        injury=injury,
        emergency=emergency,
        landmark_text=landmark,
        summary_en=kw.get("summary", "summary"),
        confidence=confidence,
        method="keywords",
        missing_fields=[],
    )


def M(i: int, name: str, kind: str = "landmark") -> LandmarkMatch:
    return LandmarkMatch(
        landmark_id=i, name=name, ward_id="w", lat=12.9, lng=77.6, score=95, kind=kind
    )


SONY = M(9, "Sony World Signal")


def keys(actions) -> list[str]:
    return [a.key if isinstance(a, Say) else type(a).__name__ for a in actions]


def said(actions) -> str:
    return " ".join(a.text for a in actions if isinstance(a, Say))


def test_greeting_asks_for_problem_and_place():
    d = Dialogue()
    assert keys(d.start()) == ["greeting"]
    assert d.stage == Stage.ISSUE


def test_happy_path_pothole_with_landmark_files_on_keypad_1():
    d = Dialogue()
    d.start()
    text = "Sony World signal ke paas bada gaddha hai"
    a = d.on_utterance(text, U(Category.POTHOLE, "Sony World signal"), [SONY])
    assert keys(a) == ["ask_injury"] and d.stage == Stage.INJURY  # pothole: injury matters
    a = d.on_digit("2")
    assert keys(a) == ["confirm"]
    assert "सड़क में गड्ढा" in said(a) and "Sony World Signal के पास" in said(a)
    assert "चोट" not in said(a)
    assert d.on_digit("1") == [Submit(needs_review=False)]
    body = d.complaint("s1", "+919876543210", needs_review=False)
    assert body.category == Category.POTHOLE and body.landmark_id == 9
    assert body.landmark_text == "Sony World signal" and body.injury is False
    assert body.transcript == text and body.lang == "hi-IN"
    a = d.on_submitted("AS-1005", is_duplicate=False, reporters=1)
    assert keys(a) == ["filed", "Hangup"] and a[-1] == Hangup(Outcome.FILED)
    assert "ए एस, एक शून्य शून्य पाँच" in said(a)
    assert d.outcome == Outcome.FILED


def test_problem_first_then_place_unknown_to_the_list():
    d = Dialogue()
    a = d.on_utterance("paani nahi aa raha", U(Category.WATER), [])
    assert keys(a) == ["ask_location"]
    a = d.on_utterance("hamari gali number 4", U(None), [])  # not in the landmark list
    assert keys(a) == ["confirm"]  # water: no injury question
    assert "जगह: hamari gali number 4" in said(a)
    body = d.complaint("s", "c", False)
    assert body.landmark_id is None and body.landmark_text == "hamari gali number 4"
    assert body.category == Category.WATER  # a place-only answer doesn't change the problem


def test_several_places_are_offered_on_the_keypad():
    d = Dialogue()
    stations = [M(1, "Cantonment Station"), M(2, "Yeshwantpur Station"), M(3, "KR Puram Station")]
    a = d.on_utterance(
        "railway station ke paas kachra", U(Category.GARBAGE, "railway station"), stations
    )
    assert keys(a) == ["pick_place"]
    assert "Yeshwantpur Station के लिए 2 दबाइए" in said(a) and "0 दबाइए" in said(a)
    assert d.on_digit("7") == []  # not an option: ignored
    a = d.on_digit("2")
    assert keys(a) == ["ask_injury"] and d.draft.landmark.landmark_id == 2


def test_place_can_be_picked_by_voice_or_skipped_with_0():
    d = Dialogue()
    two = [M(1, "Majestic Bus Station"), M(2, "Shivajinagar Bus Station")]
    d.on_utterance("bus stand ke paas light kharab", U(Category.STREETLIGHT, "bus stand"), two)
    assert d.place_query("shivajinagar", None) == "shivajinagar"
    a = d.on_utterance("shivajinagar wala", None, [two[1]])
    assert keys(a) == ["confirm"] and d.draft.landmark.name == "Shivajinagar Bus Station"

    d = Dialogue()
    d.on_utterance("bus stand ke paas light kharab", U(Category.STREETLIGHT, "bus stand"), two)
    a = d.on_digit("0")
    assert keys(a) == ["confirm"] and d.draft.landmark is None
    assert "जगह: bus stand" in said(a)


def test_area_is_read_back_as_an_area():
    d = Dialogue()
    understood = U(Category.DRAIN, "koramangala", injury=False)
    a = d.on_utterance("koramangala mein naali band", understood, [M(40, "Koramangala", "area")])
    assert "Koramangala इलाके में" in said(a)


def test_spoken_yes_files_and_spoken_no_corrects_once_then_cancels():
    d = Dialogue()
    d.on_utterance("paani nahi aa raha sony world ke paas", U(Category.WATER, "sony world"), [SONY])
    assert d.stage == Stage.CONFIRM
    a = d.on_utterance("नहीं, गलत है")
    assert keys(a) == ["correction"] and d.stage == Stage.ISSUE and d.draft.category is None
    a = d.on_utterance(
        "kachra pada hai sony world ke paas", U(Category.GARBAGE, "sony world"), [SONY]
    )
    assert keys(a) == ["ask_injury"]
    a = d.on_utterance("nahi kisi ko chot nahi lagi", U(injury=False))
    assert keys(a) == ["confirm"] and "रद्द करने के लिए 2" in said(a)  # no second correction
    a = d.on_digit("2")
    assert a[-1] == Hangup(Outcome.CANCELLED) and keys(a)[0] == "cancelled"

    d = Dialogue()
    d.on_utterance("paani nahi aa raha sony world ke paas", U(Category.WATER, "sony world"), [SONY])
    assert d.on_utterance("हाँ जी, सही है") == [Submit(needs_review=False)]


def test_unclear_answer_at_confirm_gets_a_short_reminder_never_a_filing():
    d = Dialogue()
    d.on_utterance("paani nahi aa raha sony world ke paas", U(Category.WATER, "sony world"), [SONY])
    for _ in range(5):
        a = d.on_utterance("hello hello")
        assert keys(a) == ["confirm_again"] and not any(isinstance(x, Submit) for x in a)


def test_silence_asks_again_then_gives_up_without_filing():
    d = Dialogue()
    d.start()
    a = d.on_silence()
    assert keys(a) == ["not_heard"] and said(a) == P.NOT_HEARD + P.ASK_ISSUE
    a = d.on_silence()
    assert a[-1] == Hangup(Outcome.GAVE_UP)  # never heard anything: call again later


def test_silence_at_the_read_back_never_files():
    d = Dialogue()
    d.on_utterance("paani nahi aa raha sony world ke paas", U(Category.WATER, "sony world"), [SONY])
    assert keys(d.on_silence()) == ["not_heard"]
    a = d.on_silence()
    assert a[-1] == Hangup(Outcome.NO_ANSWER) and not any(isinstance(x, Submit) for x in a)


def test_speech_resets_the_silence_count():
    d = Dialogue()
    d.on_silence()
    d.on_utterance("paani nahi aa raha", U(Category.WATER), [])
    assert keys(d.on_silence()) == ["not_heard"]  # first silence at the new question


def test_not_understood_three_times_offers_filing_for_review():
    d = Dialogue()
    a = d.on_utterance("hmm", U(None, confidence=0.3))
    assert keys(a) == ["not_understood"] and said(a).startswith(P.NOT_UNDERSTOOD)
    d.on_utterance("woh wahan", U(None, confidence=0.3))
    a = d.on_utterance("arre bhai", U(None, confidence=0.3))
    assert keys(a) == ["fallback_offer"] and d.stage == Stage.FALLBACK
    assert d.on_digit("1") == [Submit(needs_review=True)]
    body = d.complaint("s", "c", needs_review=True)
    assert body.needs_review and body.category == Category.OTHER
    assert body.transcript == "hmm / woh wahan / arre bhai"
    a = d.on_submitted("AS-1010", False, 1)
    assert a[-1] == Hangup(Outcome.FILED_FOR_REVIEW)


def test_fallback_can_be_declined_or_ignored():
    d = Dialogue(max_misses=1)
    d.on_utterance("hmm", U(None, confidence=0.3))
    assert d.stage == Stage.FALLBACK
    assert d.on_digit("2")[-1] == Hangup(Outcome.CANCELLED)

    d = Dialogue(max_misses=1)
    d.on_utterance("hmm", U(None, confidence=0.3))
    d.on_silence()
    assert d.on_silence()[-1] == Hangup(Outcome.GAVE_UP)


def test_understanding_service_down_counts_as_not_understood():
    d = Dialogue()
    assert keys(d.on_utterance("gaddha hai", None, [])) == ["not_understood"]


def test_low_confidence_category_is_asked_again():
    d = Dialogue()
    a = d.on_utterance("gaddha", U(Category.POTHOLE, confidence=0.5))
    assert keys(a) == ["not_understood"] and d.draft.category is None


def test_emergency_tells_them_to_call_112_and_continues_as_critical():
    d = Dialogue()
    a = d.on_utterance("bijli ka taar gir gaya hai current aa raha hai", U(None, emergency=True))
    assert keys(a) == ["emergency", "ask_location"]
    assert "112" in said(a)
    a = d.on_utterance("sony world signal", U(None, "sony world signal"), [SONY])
    assert keys(a) == ["confirm"]  # no injury question in an emergency
    assert "आपातकालीन" in said(a)
    body = d.complaint("s", "c", False)
    assert body.emergency and body.category == Category.OTHER
    a = d.on_utterance("aag lag gayi", U(None, emergency=True))  # at confirm: not re-warned
    assert "emergency" not in keys(a)


def test_injury_from_words_or_keypad():
    d = Dialogue()
    d.on_utterance("gaddha hai sony world ke paas", U(Category.POTHOLE, "sony world"), [SONY])
    assert keys(d.on_utterance("pata nahi", U())) == ["not_understood"]  # neither yes nor no
    a = d.on_utterance("haan ek aadmi gir gaya", U(injury=True))
    assert keys(a) == ["confirm"] and "किसी को चोट लगी है" in said(a)
    assert d.complaint("s", "c", False).injury is True


def test_keypad_is_ignored_where_it_means_nothing():
    d = Dialogue()
    assert d.on_digit("1") == [] and d.stage == Stage.ISSUE


def test_too_many_turns_offers_review():
    d = Dialogue(max_turns=2, max_misses=99)
    d.on_utterance("a", U(None, confidence=0.3))
    d.on_utterance("b", U(None, confidence=0.3))
    assert keys(d.on_utterance("c", U(None, confidence=0.3))) == ["fallback_offer"]


def test_filing_failure_apologises_and_hangs_up():
    d = Dialogue()
    d.on_utterance("paani nahi aa raha sony world ke paas", U(Category.WATER, "sony world"), [SONY])
    d.on_digit("1")
    a = d.on_submit_failed()
    assert a[-1] == Hangup(Outcome.FAILED) and said(a) == P.FAILED


def test_nothing_happens_after_the_call_is_decided():
    d = Dialogue()
    d.on_utterance("paani nahi aa raha sony world ke paas", U(Category.WATER, "sony world"), [SONY])
    d.on_digit("1")
    assert d.on_utterance("hello") == [] and d.on_silence() == [] and d.on_digit("1") == []
    assert d.on_timeout() == []


def test_timeout_ends_without_filing():
    d = Dialogue()
    assert d.on_timeout()[-1] == Hangup(Outcome.GAVE_UP)


def test_collected_and_place_query_follow_the_stage():
    d = Dialogue()
    assert d.place_query("gaddha hai", U(Category.POTHOLE)) is None  # no place words
    assert d.place_query("x", U(Category.POTHOLE, "sony world")) == "sony world"
    d.on_utterance("paani nahi aa raha", U(Category.WATER), [])
    assert d.stage == Stage.LOCATION
    assert d.place_query("hsr layout", U(None)) == "hsr layout"  # the whole answer is the place
    assert d.collected() == {"category": "water", "location": None, "injury": None}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("हाँ", True),
        ("haan ji sahi hai", True),
        ("जी बिल्कुल", True),
        ("ok", True),
        ("नहीं", False),
        ("सही नहीं है", False),  # "no" wins
        ("galat hai", False),
        ("isko badal do", False),
        ("इसे बदलना है", False),
        ("hello", None),
        ("पता नहीं", None),  # "I don't know" is not a no
        ("pata nahi bhai", None),
        ("", None),
    ],
)
def test_yes_no(text, expected):
    assert yes_no(text) is expected


def test_ticket_number_is_read_digit_by_digit():
    assert spell_ticket("AS-1002") == "ए एस, एक शून्य शून्य दो"
    assert "3 लोगों" in filed_text("AS-1002", is_duplicate=True, reporters=3)
