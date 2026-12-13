"""What speech-to-text returned, made usable on noisy and unclear lines.

- clean(): speech-to-text sometimes loops on noise ("Near Lemon Tree Hotel. Near Lemon Tree
  Hotel. Near Lemon"): repeats are said once. Common mishearings of complaint words are put
  right ("portal", "porthole" -> "pothole", from real calls).
- is_noise(): what the fallback model (Whisper) writes for noise alone ("Thank you.", "...")
  is nothing heard.
- line_kind(): "Hello? Can you hear me?" is a line check, "wait, one minute" asks the agent to
  hold on. Neither is an answer to the question, so neither counts as a miss.
"""

import re

# Whole transcripts that are noise, not speech (Whisper's well-known inventions on silence).
_NOISE = {
    "", "you", "thank you", "thanks", "thank you very much", "thanks for watching",
    "thank you for watching", "please subscribe", "subscribe", "bye", "music", "applause",
    "silence", "noise", "hmm", "hm", "mm", "mmm", "uh", "um", "ah", "oh", "huh",
}  # fmt: skip

# Heard instead of the complaint word on phone lines (word boundaries; case ignored).
_MISHEARD = (
    (
        r"\b(?:port\s?holes?|portals?|pot\s?holes|pot\s?hole|potols?|pothols?|pot-holes?)\b",
        "pothole",
    ),
)

# A caller checking the line is there ("Hello?", "can you hear me?").
_LINE_CHECK = (
    "hello", "helo", "hallo", "hullo", "hi", "can you hear me", "are you there", "anyone there",
    "is anyone there", "can you hear", "you there", "हेलो", "हैलो", "हलो", "हेल्लो",
    "सुनाई दे रहा", "आवाज़ आ रही", "आवाज आ रही", "सुन रहे हो", "सुन रहे हैं",
    "sunai de raha", "awaaz aa rahi", "sun rahe ho",
)  # fmt: skip
# A caller asking the agent to hold on.
_HOLD = (
    "wait", "one second", "one minute", "a second", "a minute", "just a second",
    "just a minute", "hold on", "give me a second", "give me a minute", "ek minute",
    "ek second", "ek sec", "ruko", "rukiye", "rukie", "ruk jao", "thoda ruko",
    "एक मिनट", "एक सेकंड", "रुको", "रुकिए", "रुक जाओ", "ज़रा रुकिए", "जरा रुकिए", "थोड़ा रुको",
)  # fmt: skip
# Words that may come with a line check or a hold without adding anything.
_FILLER = {
    "please", "sir", "madam", "ji", "हाँ", "जी", "ok", "okay", "yes", "yeah", "the", "me", "i",
    "am", "is", "just", "uh", "um", "hmm", "a", "and", "so", "sorry", "bhai", "भाई",
    "can", "you", "hear", "there", "are", "anyone",
}  # fmt: skip
MAX_SHORT_WORDS = 7


def words(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", text.casefold()).split()


def _norm(text: str) -> str:
    return " ".join(words(text))


def clean(text: str) -> str:
    """Repeats said once, a cut-off repeat dropped, mishearings put right."""
    text = " ".join(text.split())
    if not text:
        return ""
    # Sentences: drop one that repeats (or only begins) the sentence before it.
    parts = [p.strip() for p in re.split(r"(?<=[.!?।])\s+", text) if p.strip()]
    kept: list[str] = []
    for part in parts:
        if kept:
            this, before = _norm(part), _norm(kept[-1])
            if this and (this == before or before.startswith(this)):
                continue
        kept.append(part)
    text = " ".join(kept)
    # Phrases repeated back to back inside a sentence: "Shiva Temple Shiva Temple".
    for n in range(6, 1, -1):
        text = re.sub(
            r"\b((?:[\w'-]+[\s,]+){" + str(n - 1) + r"}[\w'-]+)(?:[\s,.]+\1\b)+",
            r"\1",
            text,
            flags=re.IGNORECASE,
        )
    for pattern, right in _MISHEARD:
        text = re.sub(pattern, right, text, flags=re.IGNORECASE)
    return text.strip()


def is_noise(text: str) -> bool:
    """The transcript of noise, not of anything the caller said."""
    return _norm(text) in _NOISE


def _only(text: str, phrases: tuple[str, ...]) -> bool:
    """`text` is one of `phrases`, perhaps repeated, with only filler words around it."""
    said = _norm(text)
    if not said or len(said.split()) > MAX_SHORT_WORDS:
        return False
    found = False
    for phrase in sorted(phrases, key=len, reverse=True):
        p = _norm(phrase)
        if re.search(rf"(?<!\w){re.escape(p)}(?!\w)", said):
            found = True
            said = re.sub(rf"(?<!\w){re.escape(p)}(?!\w)", " ", said)
    return found and all(w in _FILLER for w in said.split())


def line_kind(text: str) -> str | None:
    """ "check" (is anyone there?), "hold" (wait a moment) or None (an answer)."""
    if _only(text, _HOLD):
        return "hold"
    if _only(text, _LINE_CHECK):
        return "check"
    return None
