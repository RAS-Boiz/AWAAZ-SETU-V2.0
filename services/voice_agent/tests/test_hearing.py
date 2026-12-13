"""What speech-to-text returned, made usable: real transcripts from staging calls."""

import pytest

from voice_agent.hearing import clean, is_noise, line_kind


@pytest.mark.parametrize(
    ("heard", "cleaned"),
    [
        ("Near Lemon Tree Hotel. Near Lemon Tree Hotel. Near Lemon", "Near Lemon Tree Hotel."),
        ("Shiva Temple Shiva Temple.", "Shiva Temple."),
        (
            "There's a portal near my area in Electronic City.",
            "There's a pothole near my area in Electronic City.",
        ),
        ("I saw a porthole near Kaadu Peesina Halli.", "I saw a pothole near Kaadu Peesina Halli."),
        ("Potol.", "pothole."),
        ("अह Marathahalli में एक portal है", "अह Marathahalli में एक pothole है"),
        # Left alone: what the caller meant is already clear.
        ("No, no one got hurt.", "No, no one got hurt."),
        ("Area name is Electronic City.", "Area name is Electronic City."),
        ("Indiranagar. Indiranagar Main Road.", "Indiranagar. Indiranagar Main Road."),
        ("", ""),
    ],
)
def test_clean(heard, cleaned):
    assert clean(heard) == cleaned


@pytest.mark.parametrize("heard", ["Thank you.", "...", "you", "Thanks for watching!", " "])
def test_what_noise_turns_into_is_nothing_heard(heard):
    assert is_noise(heard)


@pytest.mark.parametrize("heard", ["Yes.", "हाँ।", "No.", "Cubbon Park.", "1"])
def test_short_answers_are_not_noise(heard):
    assert not is_noise(heard)


@pytest.mark.parametrize(
    ("heard", "kind"),
    [
        ("Hello.", "check"),
        ("Hello? Can you hear me?", "check"),
        ("Hi.", "check"),
        ("हेलो?", "check"),
        ("Hello hello, are you there?", "check"),
        ("Wait wait.", "hold"),
        ("ek minute ruko", "hold"),
        ("One second please.", "hold"),
        ("ज़रा रुकिए", "hold"),
        # Answers, even when they begin like a line check.
        ("Hello, there is a pothole near Silk Board", None),
        ("Wait, the place is wrong", None),
        ("Okay. This will do.", None),
        ("Yes.", None),
        ("हाँ", None),
    ],
)
def test_line_kind(heard, kind):
    assert line_kind(heard) == kind
