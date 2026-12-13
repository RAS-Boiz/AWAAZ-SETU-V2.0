"""The conversation machine, path by path. No I/O: understanding and places are given."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from awaaz_contracts.models import (
    CallbackReason,
    Category,
    ComplaintCreated,
    LandmarkMatch,
    LocationSource,
    PlacePoint,
    UnderstandResult,
)
from voice_agent.dialogue import (
    MAX_PLACE_ASKS,
    Dialogue,
    Hangup,
    Outcome,
    P,
    RequestCallback,
    Say,
    Stage,
    Submit,
    filed_text,
    spell_ticket,
    spoken_digit,
    which_wrong,
    within_words,
    yes_no,
)
from voice_agent.lang import EN, in_script, place_clarify_prompt, place_unclear_text

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
OK = Submit(needs_review=False)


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


def created(number="AS-1005", dup=False, reporters=1, department="Roads", days=7):
    return ComplaintCreated(
        complaint_id=uuid.uuid4(),
        ticket_id=uuid.uuid4(),
        ticket_number=number,
        is_duplicate=dup,
        reporter_count=reporters,
        department=department,
        deadline_at=NOW + timedelta(days=days) if days is not None else None,
    )


SONY = M(9, "Sony World Signal")


def PP(name: str = "Ratna Supermarket", lat: float = 12.93, lng: float = 77.68) -> PlacePoint:
    """A spot the map search (Ola Maps) found."""
    return PlacePoint(name=name, address=f"{name}, Bellandur", lat=lat, lng=lng, accuracy_m=100)


WATER_AT_SONY = ("paani nahi aa raha sony world ke paas", U(Category.WATER, "sony world"), [SONY])


def keys(actions) -> list[str]:
    return [a.key if isinstance(a, Say) else type(a).__name__ for a in actions]


def said(actions) -> str:
    return " ".join(a.text for a in actions if isinstance(a, Say))


def place_yes(d: Dialogue, how: str = "1") -> list:
    """Answer "is the problem near X?" with yes (keypad 1, or spoken)."""
    assert d.stage == Stage.PLACE_CHECK, d.stage
    return d.on_digit(how) if how.isdigit() else d.on_utterance(how)


def at_confirm() -> Dialogue:
    d = Dialogue()
    assert keys(d.on_utterance(*WATER_AT_SONY)) == ["check_place"]
    place_yes(d)
    assert d.stage == Stage.CONFIRM
    return d


def test_greeting_asks_for_problem_and_place():
    d = Dialogue()
    assert keys(d.start()) == ["greeting"]
    assert d.stage == Stage.ISSUE


def test_happy_path_pothole_with_landmark_files_on_keypad_1():
    d = Dialogue()
    d.start()
    text = "Sony World signal ke paas bada gaddha hai"
    a = d.on_utterance(text, U(Category.POTHOLE, "Sony World signal"), [SONY])
    assert keys(a) == ["check_place"] and "क्या समस्या Sony World Signal के पास है?" in said(a)
    a = place_yes(d)
    assert keys(a) == ["ask_injury"] and d.stage == Stage.INJURY  # pothole: injury matters
    a = d.on_digit("2")
    assert keys(a) == ["confirm"]
    assert "सड़क में गड्ढा" in said(a) and "Sony World Signal के पास" in said(a)
    assert "चोट" not in said(a)
    assert d.on_digit("1") == [OK]
    body = d.complaint("s1", "+919876543210", OK)
    assert body.category == Category.POTHOLE and body.landmark_id == 9
    assert body.landmark_text == "Sony World signal" and body.injury is False
    assert body.transcript == text and body.lang == "hi-IN"
    assert body.callback_reason is None and not body.needs_review
    a = d.on_submitted(created(), now=NOW)
    assert keys(a) == ["filed", "replay_options"] and d.stage == Stage.REPLAY
    assert "ए एस, एक शून्य शून्य पाँच" in said(a)
    assert "सड़क विभाग" in said(a) and "7 दिन के अंदर" in said(a)  # department + deadline
    assert d.outcome == Outcome.FILED


def test_injury_asks_about_ambulance_and_records_the_answer_without_claiming_dispatch():
    d = Dialogue(lang="en-IN")
    actions = d.on_utterance(
        "pothole near Green Glen Layout, Bellandur; five people injured",
        U(Category.POTHOLE, "Green Glen Layout, Bellandur", injury=True),
        [M(12, "Green Glen Layout", "area")],
    )
    assert d.stage == Stage.LOCATION and keys(actions) == ["ask_location"]
    actions = d.on_utterance("near the main road", U(), [])  # not yet an exact spot
    assert d.stage == Stage.LOCATION and keys(actions) == ["ask_location"]
    actions = d.on_utterance("opposite Ratna supermarket", U(), [], point=PP())
    assert keys(actions) == ["check_place"] and "near Ratna Supermarket?" in said(actions)
    actions = place_yes(d, "yes")
    assert d.stage == Stage.AMBULANCE and keys(actions) == ["ask_ambulance"]
    assert "cannot dispatch an ambulance" in said(actions)
    assert "hospital" not in said(actions) and "alerted" not in said(actions)

    actions = d.on_digit("1")
    assert actions == [Submit(needs_review=False)]
    assert d.draft.emergency and d.draft.ambulance_requested is True
    body = d.complaint("s", "c", actions[0])
    assert "five people injured" in body.transcript
    assert "Ambulance assistance requested: yes" in body.transcript
    assert body.emergency and body.injury

    actions = d.on_submitted(created("AS-1099"))
    assert keys(actions) == ["filed", "replay_options"]
    assert d.stage == Stage.REPLAY
    repeated = d.on_digit("1")
    assert keys(repeated) == ["repeat_ticket", "replay_options"]
    assert "Ratna Supermarket" in said(repeated) and "AS" not in said(repeated)
    ended = d.on_digit("2")
    assert ended[-1] == Hangup(Outcome.EMERGENCY)


def test_problem_first_then_place_unknown_to_the_list():
    d = Dialogue()
    a = d.on_utterance("paani nahi aa raha", U(Category.WATER), [])
    assert keys(a) == ["ask_location"]
    a = d.on_utterance("hamari gali number 4", U(None), [])  # not in the list, not on the map
    assert keys(a) == ["ask_location"] and said(a) == place_clarify_prompt("hi-IN")
    a = d.on_utterance("pata nahi", U(None), [])
    assert keys(a) == ["ask_location"]  # one "I don't know": asked once more
    a = d.on_utterance("mujhe nahi pata", U(None), [])
    assert keys(a) == ["place_unclear", "confirm"]  # water: no injury question
    assert said(a).startswith(place_unclear_text("hi-IN"))
    assert "जगह: hamari gali number 4" in said(a)
    body = d.complaint("s", "c", OK)
    assert body.landmark_id is None and body.landmark_text == "hamari gali number 4"
    assert body.lat is None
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
    assert keys(d.on_utterance("दो", None, [])) == ["confirm"]  # the spoken number
    assert d.draft.landmark.name == "Shivajinagar Bus Station"

    d = Dialogue()
    d.on_utterance("bus stand ke paas light kharab", U(Category.STREETLIGHT, "bus stand"), two)
    a = d.on_digit("0")  # none of these: asked for a more exact spot
    assert keys(a) == ["ask_location"] and d.draft.landmark is None
    assert d.draft.landmark_text == "bus stand"


def test_area_is_read_back_as_an_area():
    d = Dialogue()
    understood = U(Category.DRAIN, "koramangala", injury=False)
    a = d.on_utterance("koramangala mein naali band", understood, [M(40, "Koramangala", "area")])
    assert d.stage == Stage.LOCATION and "Koramangala" in said(a)
    a = d.on_utterance("80 feet road", U(), [])
    assert keys(a) == ["ask_location"]  # a road is not yet a spot
    d.on_utterance("pata nahi", U(), [])
    a = d.on_utterance("pata nahi", U(), [])
    assert keys(a) == ["place_unclear", "confirm"]
    assert "Koramangala, near 80 feet road" in said(a)


def test_place_correction_during_injury_answer_replaces_the_old_area():
    d = Dialogue(lang="en-IN")
    d.on_utterance("pothole in my area", U(Category.POTHOLE), [])
    d.on_utterance("Indiranagar", U(None, "Indiranagar"), [M(1, "Indiranagar", "area")])
    d.on_utterance("near the metro", U(), [], point=PP("Indiranagar Metro Station"))
    place_yes(d)
    assert d.stage == Stage.INJURY

    text = "Yes, one person was injured. No, not Indiranagar; Bellandur bus stop."
    actions = d.on_utterance(
        text, U(injury=True, landmark="Bellandur"), [M(2, "Bellandur", "area")]
    )
    assert d.draft.landmark is not None and d.draft.landmark.name == "Bellandur"
    assert d.draft.point is None  # the old spot went with the old place
    assert d.stage == Stage.LOCATION and keys(actions) == ["ask_location"]


def test_spoken_yes_files():
    d = at_confirm()
    assert d.on_utterance("हाँ जी, सही है") == [OK]


def test_unclear_answer_at_confirm_gets_a_short_reminder_never_a_filing():
    d = Dialogue(max_misses=99)
    d.on_utterance(*WATER_AT_SONY)
    place_yes(d)
    for _ in range(2):
        a = d.on_utterance("hello hello")
        assert keys(a) == ["confirm_again"] and not any(isinstance(x, Submit) for x in a)
    # The third time round goes nowhere either: a person calls back. Saved for review only.
    assert d.on_utterance("hello hello") == [
        Submit(needs_review=True, callback=CallbackReason.NOT_UNDERSTOOD)
    ]


def test_speech_resets_the_silence_count():
    d = Dialogue()
    d.on_silence()
    d.on_utterance("paani nahi aa raha", U(Category.WATER), [])
    assert keys(d.on_silence()) == ["not_heard"]  # first silence at the new question


def test_understanding_service_down_counts_as_not_understood():
    d = Dialogue()
    assert keys(d.on_utterance("gaddha hai", None, [])) == ["not_understood"]


def test_low_confidence_category_is_asked_again():
    d = Dialogue()
    a = d.on_utterance("gaddha", U(Category.POTHOLE, confidence=0.5))
    assert keys(a) == ["not_understood"] and d.draft.category is None


def test_one_word_answer_after_being_asked_again_is_taken():
    """From a real outbound test call: "नाली" after the reprompt opened the keypad menu."""
    d = Dialogue()
    assert keys(d.on_utterance("घर का बाजू में है", U(None, confidence=0.3))) == ["not_understood"]
    a = d.on_utterance("नाली", U(Category.DRAIN, confidence=0.5))
    assert d.draft.category == Category.DRAIN and keys(a) == ["ask_location"]


def test_injury_from_words_or_keypad():
    d = Dialogue(lang="en-IN")
    d.on_utterance("gaddha hai sony world ke paas", U(Category.POTHOLE, "sony world"), [SONY])
    place_yes(d, "haan")
    assert keys(d.on_utterance("pata nahi", U())) == ["not_understood"]  # neither yes nor no
    a = d.on_utterance("haan ek aadmi gir gaya", U(injury=True))
    assert keys(a) == ["ask_ambulance"] and "cannot dispatch an ambulance" in said(a)
    assert d.stage == Stage.AMBULANCE
    assert d.complaint("s", "c", OK).injury is True


def test_keypad_is_ignored_where_it_means_nothing():
    d = Dialogue()
    assert d.on_digit("1") == [] and d.stage == Stage.ISSUE


def test_filing_failure_apologises_and_hangs_up():
    d = at_confirm()
    d.on_digit("1")
    a = d.on_submit_failed()
    assert a[-1] == Hangup(Outcome.FAILED) and said(a) == P.FAILED


def test_nothing_happens_after_the_call_is_decided():
    d = at_confirm()
    d.on_digit("1")
    assert d.on_utterance("hello") == [] and d.on_silence() == [] and d.on_digit("1") == []
    assert d.on_timeout() == []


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
    assert "3 लोगों" in filed_text(created("AS-1002", dup=True, reporters=3), NOW)


# ---------------------------------------------------------------- 1. targeted correction
def test_wrong_read_back_asks_place_or_complaint_and_re_asks_only_the_place():
    d = at_confirm()
    a = d.on_utterance("नहीं, गलत है")
    assert keys(a) == ["which_wrong"] and d.stage == Stage.WHICH_WRONG
    a = d.on_utterance("जगह गलत है")
    assert keys(a) == ["fix_location"] and d.stage == Stage.LOCATION
    assert d.draft.category == Category.WATER and d.draft.landmark is None  # problem kept
    indira = M(5, "Indiranagar 100ft Road")
    a = d.on_utterance("indiranagar 100 feet road", U(None, "indiranagar 100 feet road"), [indira])
    assert keys(a) == ["check_place"] and "Indiranagar 100ft Road के पास है?" in said(a)
    a = place_yes(d)
    assert keys(a) == ["confirm"] and "Indiranagar 100ft Road के पास" in said(a)
    assert d.draft.category == Category.WATER
    assert d.on_digit("1") == [OK]


def test_wrong_complaint_on_the_keypad_re_asks_only_the_problem():
    d = at_confirm()
    d.on_digit("2")
    a = d.on_digit("2")  # 2 = the complaint
    assert keys(a) == ["fix_issue"] and d.stage == Stage.ISSUE
    assert d.draft.category is None and d.draft.landmark == SONY  # place kept
    a = d.on_utterance("kachra pada hai", U(Category.GARBAGE), [])
    assert keys(a) == ["ask_injury"]  # garbage: the injury question comes back
    a = d.on_digit("2")
    assert keys(a) == ["confirm"] and "कचरा" in said(a) and "Sony World Signal" in said(a)


def test_two_corrections_then_a_third_no_hands_over_for_review():
    d = at_confirm()
    for _ in range(2):
        d.on_digit("2")
        d.on_digit("1")  # the place
        d.on_utterance("sony world", U(None, "sony world"), [SONY])
        place_yes(d)  # named again by the caller: offered again
        assert d.stage == Stage.CONFIRM
    a = d.on_digit("2")
    assert a == [Submit(needs_review=True, callback=CallbackReason.CORRECTIONS)]
    body = d.complaint("s", "c", a[0])
    assert body.needs_review and body.callback_reason == CallbackReason.CORRECTIONS
    a = d.on_submitted(created("AS-1011"))
    assert a[-1] == Hangup(Outcome.HUMAN_FALLBACK)
    assert "30 मिनट" in said(a) and spell_ticket("AS-1011") in said(a)


def test_cancel_is_still_possible():
    d = at_confirm()
    d.on_digit("2")
    assert d.on_digit("3")[-1] == Hangup(Outcome.CANCELLED)
    d = at_confirm()
    assert d.on_utterance("रद्द कर दीजिए")[-1] == Hangup(Outcome.CANCELLED)


def test_unclear_which_part_asks_again():
    d = at_confirm()
    d.on_digit("2")
    assert keys(d.on_utterance("hmm")) == ["not_understood"] and d.stage == Stage.WHICH_WRONG
    assert keys(d.on_utterance("एक")) == ["fix_location"]  # a spoken keypad digit works


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("जगह गलत है", "place"),
        ("location galat hai", "place"),
        ("शिकायत गलत है", "issue"),
        ("samasya alag hai", "issue"),
        ("जगह और शिकायत दोनों", None),
        ("pata nahi", None),
    ],
)
def test_which_wrong(text, expected):
    assert which_wrong(text) == expected


# ---------------------------------------------------------------- 2. emergency
def test_emergency_says_112_and_files_critical_at_once():
    d = Dialogue()
    a = d.on_utterance("bijli ka taar gir gaya hai current aa raha hai", U(None, emergency=True))
    assert a == [Say("emergency", P.EMERGENCY), OK]  # no questions first
    assert "112" in P.EMERGENCY
    body = d.complaint("s", "c", a[-1])
    assert body.emergency and body.category == Category.OTHER and body.landmark_id is None
    a = d.on_submitted(created("AS-1020"))
    assert keys(a) == ["filed", "replay_options"] and "112" in said(a)


def test_emergency_keeps_the_place_it_heard():
    d = Dialogue()
    d.on_utterance("paani nahi aa raha", U(Category.WATER), [])
    a = d.on_utterance("sony world pe aag lag gayi", U(None, "sony world", emergency=True), [SONY])
    assert a[-1] == OK
    body = d.complaint("s", "c", OK)
    assert body.landmark_id == SONY.landmark_id and body.emergency
    assert body.category == Category.WATER  # what was known stays


def test_emergency_with_several_places_files_with_words_only():
    d = Dialogue()
    two = [M(1, "Majestic Bus Station"), M(2, "Shivajinagar Bus Station")]
    d.on_utterance("bus stand pe aag", U(None, "bus stand", emergency=True), two)
    body = d.complaint("s", "c", OK)
    assert body.landmark_id is None and body.landmark_text == "bus stand"


# ---------------------------------------------------------------- 3. confirmation details
def test_confirmation_says_department_and_deadline():
    text = filed_text(created(department="Water Supply (BWSSB)", days=1), NOW)
    assert "जल आपूर्ति विभाग" in text and "1 दिन के अंदर" in text
    dup = filed_text(created(dup=True, reporters=4, department="Electrical", days=2), NOW)
    assert "4 लोगों" in dup and "बिजली विभाग" in dup and "2 दिन के अंदर" in dup
    assert "विभाग" not in filed_text(created(department=""), NOW)  # old stored responses
    assert "अंदर" not in filed_text(created(days=-1), NOW)  # an overdue ticket: no deadline


def test_within_words():
    assert within_words(NOW + timedelta(hours=36), NOW) == "36 घंटे के अंदर"
    assert within_words(NOW + timedelta(days=2), NOW) == "2 दिन के अंदर"
    assert within_words(NOW + timedelta(days=7, minutes=-1), NOW) == "7 दिन के अंदर"
    assert within_words(None, NOW) is None


# ---------------------------------------------------------------- 4. keypad categories
def test_second_failure_offers_numbered_categories():
    d = Dialogue()
    a = d.on_utterance("hmm", U(None, confidence=0.3))
    assert keys(a) == ["not_understood"]
    a = d.on_utterance("woh wahan", U(None, confidence=0.3))
    assert keys(a) == ["category_menu"] and d.stage == Stage.CATEGORY_MENU
    assert "सड़क में गड्ढे के लिए 1" in said(a) and "6 दबाइए" in said(a)
    assert keys(d.on_digit("9")) == ["not_understood"]  # not an option: the menu again
    a = d.on_digit("3")
    assert d.draft.category == Category.GARBAGE and keys(a) == ["ask_location"]


def test_category_menu_by_voice():
    d = Dialogue(stage=Stage.CATEGORY_MENU)
    assert keys(d.on_utterance("चार", U(None, confidence=0.2))) == ["ask_location"]
    assert d.draft.category == Category.STREETLIGHT
    d = Dialogue(stage=Stage.CATEGORY_MENU)
    d.on_utterance("naali", U(Category.DRAIN, confidence=0.4))  # low confidence is fine here
    assert d.draft.category == Category.DRAIN


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3", "3"), ("तीन", "3"), ("teen dabaya", "3"), ("एक या दो", None), ("hello", None)],
)
def test_spoken_digit(text, expected):
    assert spoken_digit(text) == expected


# ---------------------------------------------------------------- 5. human fallback
def test_not_understood_four_times_files_for_review_with_a_callback():
    d = Dialogue()
    for text in ("hmm", "woh wahan", "arre bhai"):
        d.on_utterance(text, U(None, confidence=0.3))
    a = d.on_utterance("kya", U(None, confidence=0.3))
    assert a == [Submit(needs_review=True, callback=CallbackReason.NOT_UNDERSTOOD)]
    body = d.complaint("s", "c", a[0])
    assert body.needs_review and body.category == Category.OTHER
    assert body.transcript == "hmm / woh wahan / arre bhai / kya"
    a = d.on_submitted(created("AS-1010"))
    assert a[-1] == Hangup(Outcome.HUMAN_FALLBACK) and "30 मिनट" in said(a)


def test_two_silences_with_nothing_said_log_only_a_callback():
    d = Dialogue()
    d.start()
    a = d.on_silence()
    assert keys(a) == ["not_heard"] and said(a) == P.NOT_HEARD + P.ASK_ISSUE
    a = d.on_silence()
    assert a == [RequestCallback(CallbackReason.SILENCE)] and d.stage == Stage.SUBMITTING
    a = d.on_callback_logged()
    assert a[-1] == Hangup(Outcome.CALLBACK) and "30 मिनट" in said(a)


def test_two_silences_at_the_read_back_save_it_for_review_not_as_confirmed():
    d = at_confirm()
    assert keys(d.on_silence()) == ["not_heard"]
    a = d.on_silence()
    assert a == [Submit(needs_review=True, callback=CallbackReason.SILENCE)]


def test_core_api_down_after_retry_hands_over():
    d = Dialogue()
    a = d.on_core_down("gaddha hai sony world ke paas")
    assert a == [Submit(needs_review=True, callback=CallbackReason.SYSTEM_ERROR)]
    assert d.draft.transcripts == ["gaddha hai sony world ke paas"]
    assert d.on_core_down("again") == []  # already handing over


def test_timeout_and_too_many_turns_hand_over():
    assert Dialogue().on_timeout() == [RequestCallback(CallbackReason.TOO_LONG)]
    d = Dialogue(max_turns=2, max_misses=99)
    d.on_utterance("a", U(None, confidence=0.3))
    d.on_utterance("b", U(None, confidence=0.3))
    a = d.on_utterance("c", U(None, confidence=0.3))
    assert a == [Submit(needs_review=True, callback=CallbackReason.NOT_UNDERSTOOD)]


# ---------------------------------------------------------------- 7. session snapshot
def test_snapshot_is_plain_json():
    d = at_confirm()
    snap = json.loads(json.dumps(d.snapshot()))
    assert snap["stage"] == "confirm" and snap["draft"]["category"] == "water"
    assert snap["draft"]["landmark"]["landmark_id"] == SONY.landmark_id


# ---------------------------------------------------------------- lines the AI may word
def test_questions_and_the_read_back_carry_ai_hints():
    d = Dialogue()
    d.start()
    (ask,) = d.on_utterance("sadak mein gaddha", U(Category.POTHOLE))
    assert isinstance(ask, Say) and ask.ai is not None
    assert ask.ai.purpose == "ask_location" and ask.ai.question == P.ASK_LOCATION
    (check,) = d.on_utterance("Sony World", U(landmark="Sony World"), [SONY])
    assert isinstance(check, Say) and check.ai is None  # the place name is said word for word
    (ask,) = place_yes(d)
    assert ask.ai is not None and ask.ai.purpose == "ask_injury"
    (confirm,) = d.on_utterance("nahi", U(injury=False))
    assert confirm.ai is not None and confirm.ai.purpose == "confirm"
    assert confirm.ai.tail == P.CONFIRM_KEYS + P.CHANGE
    assert confirm.text == confirm.ai.question + confirm.ai.tail
    assert d.known() == {
        "problem": EN.categories[Category.POTHOLE],
        "summary": "summary",
        "place": "Sony World Signal",
        "injured": False,
    }


def test_keypad_lines_are_never_ai_worded():
    d = Dialogue()
    d.start()
    d.on_utterance("hmm", U())
    (menu,) = d.on_utterance("hmm", U())  # second miss: the keypad menu
    assert d.stage == Stage.CATEGORY_MENU and menu.ai is None


def test_an_answer_judged_not_a_place_is_asked_again():
    d = Dialogue()
    d.start()
    d.on_utterance("sadak mein gaddha", U(Category.POTHOLE))
    (again,) = d.on_utterance("mera naam Ravi hai", U(), place_ok=False)
    assert d.stage == Stage.LOCATION and d.draft.landmark_text is None
    assert again.key == "not_understood" and again.ai is not None
    assert again.ai.purpose == "not_understood"
    d.on_utterance("5th cross ke paas", U())  # place_ok defaults to True: taken as the place
    assert d.draft.landmark_text == "5th cross ke paas"


@pytest.mark.parametrize(
    ("text", "lang", "ok"),
    [
        ("यह गड्ढा कहाँ है? Sony World के पास?", "hi-IN", True),
        ("ಸೋನಿ ವರ್ಲ್ಡ್ ಸಿಗ್ನಲ್ ಬಳಿ ಗುಂಡಿ ಇದೆ.", "kn-IN", True),
        ("नमस्ते रवि जी, समस्या कहाँ है?", "kn-IN", False),  # Hindi on a Kannada call
        ("சோனி வேர்ல்ட் சிக்னல் அருகே", "ta-IN", True),
        ("సోనీ వరల్డ్ సిగ్నల్ దగ్గర", "te-IN", True),
        ("Where exactly is the pothole?", "en-IN", True),
        ("समस्या कहाँ है?", "en-IN", False),
        # Seen on staging: Hinglish in English letters on an English call.
        ("Aap ek sadak par gaddha hone ki report kar rahe hain Bellandur mein.", "en-IN", False),
        ("You are reporting a pothole at Sony World Signal.", "en-IN", True),
        ("123 ?", "hi-IN", False),
    ],
)
def test_ai_lines_must_be_in_the_call_language(text, lang, ok):
    assert in_script(text, lang) is ok


@pytest.mark.parametrize(
    ("stage_setup", "need"),
    [
        ([], "issue"),
        ([("sadak mein gaddha", "pothole")], "location"),
    ],
)
def test_a_re_ask_says_what_is_still_missing(stage_setup, need):
    """On staging the AI asked for the road while the problem was still missing."""
    d = Dialogue()
    d.start()
    for text, cat in stage_setup:
        d.on_utterance(text, U(Category(cat)))
    (again,) = d.on_utterance("hmm", U(), place_ok=False)
    assert again.ai is not None and again.ai.need == need


# ---------------------------------------------------------------- loop breaker
def test_the_problem_is_never_asked_a_third_time():
    """Staging, 2026-12-12: a Tamil caller heard "what is the problem?" turn after turn
    because each turn added something else (the place, then the injury)."""
    d = Dialogue(max_misses=99)
    d.start()  # the greeting asks for the problem: once
    a = d.on_utterance("Belandur bus stop", U(landmark="Belandur bus stop"), [SONY])
    assert keys(a) == ["ask_issue"]  # twice
    a = d.on_utterance("three people got hurt", U(injury=True))
    assert keys(a) == ["category_menu"] and d.stage == Stage.CATEGORY_MENU  # not a third time


def test_the_place_is_asked_up_to_six_times_then_left_to_an_officer():
    d = Dialogue(max_misses=99)
    d.start()
    a = d.on_utterance("paani nahi aa raha", U(Category.WATER))
    assert keys(a) == ["ask_location"]
    for _ in range(MAX_PLACE_ASKS - 1):
        assert d.stage == Stage.LOCATION
        a = d.on_utterance("mera naam Ravi hai", U(), place_ok=False)  # not a place
        assert keys(a) == ["not_understood"]
    assert d.asked["location"] == MAX_PLACE_ASKS and d.misses == 0  # not the misses
    a = d.on_utterance("hmm", U(), place_ok=False)
    assert keys(a) == ["place_unclear", "confirm"] and d.place_skipped
    assert d.callback is None  # still filed; an officer places it
    assert P.no_place in said(a)
    assert d.complaint("s", "+91", Submit(needs_review=False)).landmark_id is None


def test_place_details_never_hand_the_call_to_a_person():
    """Six vague answers in a row are not "going round in circles"."""
    d = Dialogue(lang="en-IN")
    d.on_utterance("water leaking", U(Category.WATER))
    vague = ["my street", "near my house", "the main road", "by the corner", "the old lane"]
    for text in vague:
        a = d.on_utterance(text, U(), [])
        assert keys(a) == ["ask_location"] and d.callback is None
    a = d.on_utterance("next to the park", U(), [])
    assert keys(a) == ["place_unclear", "confirm"] and d.callback is None
    assert d.draft.landmark_text == "; ".join([*vague, "next to the park"])


def test_the_map_search_spot_ends_the_questions_and_is_filed():
    d = Dialogue(lang="en-IN")
    d.on_utterance("water pipe burst", U(Category.WATER))
    a = d.on_utterance("Marathahalli", U(None, "Marathahalli"), [M(5, "Marathahalli", "area")])
    assert keys(a) == ["ask_location"] and "Marathahalli" in said(a)
    assert d.place_area() is not None and d.wants_exact_place()
    spot = PP("Nagarjuna", 12.956, 77.701)
    a = d.on_utterance("Nagarjuna restaurant", U(), [], point=spot)
    assert keys(a) == ["check_place"] and "Is the problem near Nagarjuna?" in said(a)
    a = place_yes(d, "yes")
    assert keys(a) == ["confirm"] and "Nagarjuna" in said(a)
    assert not d.wants_exact_place()
    body = d.complaint("s", "c", OK)
    assert (body.lat, body.lng, body.accuracy_m) == (12.956, 77.701, 100)
    assert body.location_source == LocationSource.PLACE_SEARCH
    assert body.landmark_id == 5  # the area, for its ward
    assert body.landmark_text == (
        "Marathahalli; Nagarjuna restaurant [map: Nagarjuna, Nagarjuna, Bellandur]"
    )


def test_a_known_landmark_needs_no_map_search():
    d = Dialogue()
    d.on_utterance(*WATER_AT_SONY)
    assert d.exact_place and not d.wants_exact_place()
    assert d.complaint("s", "c", OK).lat is None  # the landmark's own point is used


def test_no_one_hurt_is_not_a_place_correction():
    """AS-1029: "No, no one got hurt." was saved as the location."""
    d = Dialogue(lang="en-IN")
    d.on_utterance("pothole", U(Category.POTHOLE))
    d.on_utterance("Silk Board junction", U(None, "Silk Board"), [M(3, "Silk Board Junction")])
    place_yes(d)
    assert d.stage == Stage.INJURY
    text = "No, no one got hurt."
    assert d.place_query(text, U(injury=False)) is None
    a = d.on_utterance(text, U(injury=False), [])
    assert keys(a) == ["confirm"]
    assert d.draft.landmark is not None and d.draft.landmark.name == "Silk Board Junction"
    assert d.draft.landmark_text == "Silk Board junction"  # their words, unchanged


def test_the_injury_asked_twice_without_an_answer_is_left_unknown():
    d = Dialogue(max_misses=99)
    d.start()
    d.on_utterance("sadak mein gaddha", U(Category.POTHOLE, "Sony World"), [SONY])
    a = place_yes(d)
    assert keys(a) == ["ask_injury"]
    a = d.on_utterance("hmm", U())
    assert keys(a) == ["not_understood"]
    a = d.on_utterance("hmm", U())
    assert keys(a) == ["confirm"] and d.injury_skipped and d.draft.injury is None


def test_three_turns_that_change_nothing_hand_the_call_to_a_person():
    d = at_confirm()
    d.max_misses = 99
    d.on_utterance("hmm")
    d.on_utterance("hmm")
    assert d.on_utterance("hmm") == [
        Submit(needs_review=True, callback=CallbackReason.NOT_UNDERSTOOD)
    ]
    assert d.callback == CallbackReason.NOT_UNDERSTOOD


def test_a_turn_that_moves_the_call_on_resets_the_stall_count():
    d = Dialogue(max_misses=99)
    d.start()
    d.on_utterance("hmm", U())  # nothing new
    assert d.stalled == 1
    d.on_utterance("paani nahi aa raha", U(Category.WATER))  # the problem: progress
    assert d.stalled == 0


def test_the_keypad_menu_missed_twice_hands_the_call_to_a_person():
    d = Dialogue(max_misses=99)
    d.start()
    d.on_utterance("hmm", U())
    d.on_utterance("hmm", U())
    assert d.stage == Stage.CATEGORY_MENU
    assert keys(d.on_digit("9")) == ["not_understood"]
    assert d.on_digit("8") == [Submit(needs_review=True, callback=CallbackReason.NOT_UNDERSTOOD)]


def test_more_than_8_turns_hand_the_call_to_a_person():
    d = Dialogue(max_misses=99)
    assert d.max_turns == 14  # room for six place questions


def test_a_correction_gets_a_fresh_question():
    d = at_confirm()
    d.max_misses = 99
    d.on_digit("2")  # wrong
    a = d.on_digit("1")  # the place
    assert keys(a) == ["fix_location"] and d.asked["location"] == 1
    a = d.on_utterance("hmm", U(), place_ok=False)
    assert keys(a) == ["not_understood"]  # can still be asked once more


# ---------------------------------------------------------------- "is it near X?"
def test_a_found_spot_is_checked_with_the_caller_before_anything_else():
    d = Dialogue(lang="en-IN")
    d.on_utterance("garbage", U(Category.GARBAGE))
    d.on_utterance("Marathahalli", U(None, "Marathahalli"), [M(5, "Marathahalli", "area")])
    a = d.on_utterance("Kalamandir", U(), [], point=PP("Kalamandir - Marathahalli"))
    assert keys(a) == ["check_place"] and d.stage == Stage.PLACE_CHECK
    assert said(a) == (
        "Is the problem near Kalamandir - Marathahalli? If yes, press 1 or say yes. "
        "If not, press 2 or say no."
    )
    assert keys(d.on_utterance("yes, that's right")) == ["ask_injury"]
    assert d.draft.point is not None


def test_no_to_the_spot_drops_it_asks_again_and_never_offers_it_again():
    d = Dialogue(lang="en-IN")
    d.on_utterance("garbage", U(Category.GARBAGE))
    d.on_utterance("Marathahalli", U(None, "Marathahalli"), [M(5, "Marathahalli", "area")])
    wrong = PP("Sri Sai Balaji PG For Gents")
    d.on_utterance("the PG", U(), [], point=wrong)
    a = d.on_digit("2")  # not there
    assert keys(a) == ["ask_location"] and d.stage == Stage.LOCATION
    assert d.draft.point is None and d.draft.landmark is not None  # the area is kept
    # The same words find the same spot: it is not offered again, the place is asked again.
    a = d.on_utterance("the PG", U(), [], point=wrong)
    assert keys(a) == ["ask_location"] and d.draft.point is None
    a = d.on_utterance("next to Kalamandir", U(), [], point=PP("Kalamandir"))
    assert keys(a) == ["check_place"] and "Kalamandir" in said(a)
    d.on_digit("1")
    assert d.draft.point is not None and d.draft.point.name == "Kalamandir"


def test_no_to_a_known_landmark_drops_it_too():
    d = Dialogue()
    d.on_utterance(*WATER_AT_SONY)
    a = d.on_utterance("nahi")
    assert keys(a) == ["ask_location"] and d.draft.landmark is None
    a = d.on_utterance("sony world ke paas", U(None, "sony world"), [SONY])
    assert keys(a) == ["ask_location"]  # the one they said no to is not offered again


def test_no_exact_spot_after_six_asks_means_an_officer_calls_back():
    d = Dialogue(lang="en-IN")
    d.on_utterance("water leaking", U(Category.WATER))
    for text in ["my street", "near my house", "the main road", "by the corner", "old lane"]:
        d.on_utterance(text, U(), [])
    a = d.on_utterance("next to the park", U(), [])
    assert keys(a) == ["place_unclear", "confirm"]
    assert "Our officer will call you back to find the place." in said(a)
    (submit,) = d.on_digit("1")
    assert submit == Submit(needs_review=False, callback=CallbackReason.PLACE_UNCLEAR)
    body = d.complaint("s", "c", submit)
    assert body.callback_reason == CallbackReason.PLACE_UNCLEAR  # a callback is logged
    a = d.on_submitted(created(), now=NOW)  # the caller still gets the ticket number
    assert keys(a) == ["filed", "replay_options"] and d.outcome == Outcome.FILED


def test_every_language_asks_the_place_check_and_promises_a_call_back():
    from voice_agent.lang import LANGUAGES, place_check_prompt

    for lang in LANGUAGES:
        line = place_check_prompt(lang, "Sony World Signal")
        assert "Sony World Signal" in line and "1" in line and "2" in line
        assert in_script(line, lang) and in_script(place_unclear_text(lang), lang)


# ---------------------------------------------------------------- noisy and unclear lines
def test_unclear_speech_is_asked_again_at_once_then_an_officer_calls_back():
    d = Dialogue(lang="en-IN")
    d.start()
    for _ in range(2):
        a = d.on_unclear()
        assert keys(a) == ["unclear"] and said(a).startswith("Sorry, the line is not clear.")
        assert EN.ASK_ISSUE in said(a)  # the question again
    assert d.on_unclear() == [RequestCallback(CallbackReason.NOISY_LINE)]  # nothing usable said


def test_unclear_speech_after_some_answers_is_saved_for_the_officer():
    d = Dialogue(lang="en-IN")
    d.on_utterance("water leaking", U(Category.WATER))
    d.on_unclear()
    d.on_unclear()
    assert d.on_unclear() == [Submit(needs_review=True, callback=CallbackReason.NOISY_LINE)]
    assert d.callback == CallbackReason.NOISY_LINE


def test_a_clear_answer_resets_the_unclear_count():
    d = Dialogue(lang="en-IN")
    d.on_unclear()
    d.on_unclear()
    d.on_utterance("water leaking", U(Category.WATER))
    assert keys(d.on_unclear()) == ["unclear"]  # counting starts again


def test_on_a_noisy_line_a_keypad_question_asks_for_keys():
    d = at_confirm()
    d.lang = "en-IN"
    for _ in range(2):
        assert keys(d.on_unclear()) == ["unclear"]
    a = d.on_unclear()
    assert keys(a) == ["keypad_only"] and "please use the keypad" in said(a)
    assert EN.CONFIRM_AGAIN in said(a)  # a short reminder, not the whole read-back
    d.on_unclear()
    assert d.on_unclear() == [Submit(needs_review=True, callback=CallbackReason.NOISY_LINE)]


def test_the_keypad_still_works_on_a_noisy_line():
    d = at_confirm()
    d.on_unclear()
    d.on_unclear()
    assert d.on_digit("1") == [OK] and d.unclear == 0


def test_hello_is_not_an_answer_and_never_a_miss():
    d = Dialogue(lang="en-IN")
    d.start()
    a = d.on_line_check()
    assert keys(a) == ["line_check"] and said(a) == "Yes, I can hear you. " + EN.ASK_ISSUE
    assert d.misses == 0 and d.turns == 0 and d.stage == Stage.ISSUE
    d.on_line_check()
    assert keys(d.on_line_check()) == ["unclear"]  # three in a row: they may not hear us


def test_wait_is_not_an_answer():
    d = at_confirm()
    a = d.on_hold()
    assert keys(a) == ["hold"] and d.stage == Stage.CONFIRM and d.misses == 0


def test_every_language_has_the_noisy_line_lines():
    from voice_agent.dialogue import callback_text
    from voice_agent.lang import (
        LANGUAGES,
        hold_text,
        keypad_only_text,
        line_check_text,
        unclear_text,
    )

    for lang in LANGUAGES:
        for line in (
            unclear_text(lang),
            keypad_only_text(lang),
            line_check_text(lang),
            hold_text(lang),
        ):
            assert line.strip() and in_script(line, lang), (lang, line)
        assert in_script(callback_text(CallbackReason.NOISY_LINE, lang=lang), lang)
