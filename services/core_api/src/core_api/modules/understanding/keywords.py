"""Word lists for the keyword method. Written in Roman Hindi / English; Devanagari input is
transliterated and folded first (see core_api.text), so "कचरा" matches "kachra".
"""

from rapidfuzz import fuzz

from awaaz_contracts.models import Category
from core_api.text import fold

CATEGORY_WORDS: dict[Category, tuple[str, ...]] = {
    Category.POTHOLE: (
        "gaddha", "gadda", "gaddhe", "gaddhon", "khadda", "khadde",
        "pothole", "potholes", "pot hole", "crater",
        # How phone speech-to-text mishears "pothole" (real calls).
        "porthole", "portholes", "port hole", "portal", "potol", "pothol", "potole",
        "sadak tooti", "sadak toot", "tooti sadak", "sadak kharab", "sadak phat",
        "road broken", "road damaged", "broken road", "road toot", "road kharab", "road ka gaddha",
        "sadak dhans", "road caved", "गड्ढा", "गड्ढे", "खड्डा", "खड्डे",
    ),
    Category.WATER: (
        "pani", "paani", "water", "nal", "tap", "pipeline", "pipe leak", "pipe toot",
        "water supply", "supply nahi", "tanker", "borewell", "jal board", "peene ka pani",
        "drinking water", "leakage", "water leak", "bwssb", "neeru", "पानी", "नल", "पाइपलाइन",
    ),
    Category.GARBAGE: (
        "kachra", "kachara", "kuda", "kooda", "kuda karkat", "garbage", "trash", "waste",
        "dustbin", "dumping", "safai", "safaai", "gandagi", "kasa", "rubbish", "litter",
        "plastic dher", "kachre ka dher", "कचरा", "कचरे", "कूड़ा", "कूड़े", "सफाई", "गंदगी",
    ),
    Category.STREETLIGHT: (
        "street light", "streetlight", "street lights", "light", "lights", "batti", "bulb",
        "lamp", "andhera", "khamba", "light pole", "pole ki light", "lamp post",
        "लाइट", "स्ट्रीट लाइट", "बत्ती", "खंभा", "खंभे", "अंधेरा",
    ),
    Category.DRAIN: (
        "nali", "naali", "naala", "nala", "drain", "drainage", "gutter", "gatar", "sewer",
        "sewage", "manhole", "chamber", "water logging", "waterlogging", "waterlogged",
        # Standing rainwater is the drain department's (Kannada, Tamil and Telugu callers
        # reach us translated to English: "water has accumulated", "flooding").
        "flood", "floods", "flooded", "flooding", "stagnant", "stagnation", "stagnated",
        "rainwater", "rain water", "standing water", "water accumulated", "water has accumulated",
        "water is accumulated", "accumulated water", "water collected", "water has collected",
        "pani bhara", "baarish ka pani", "barish ka pani", "पानी भर", "पानी जमा", "बारिश का पानी",
        "pani bhar", "pani jama", "jal bharav", "ganda pani", "chokeup", "choke", "block nali",
        "नाली", "नाला", "गटर", "मैनहोल", "सीवर", "जलभराव",
    ),
    # Common civic problems without their own department: routed to the grievance cell.
    Category.OTHER: (
        "kutta", "kutte", "kutton", "stray dog", "stray dogs", "dog bite", "कुत्ते", "कुत्ता",
        "kabza", "encroachment", "encroached", "अतिक्रमण", "कब्जा",
        "tree", "ped", "branch", "daal", "पेड़", "डाल",
        "loudspeaker", "noise", "shor", "लाउडस्पीकर", "शोर",
        "jhoola", "jhoole", "swing", "footpath", "divider", "bench",
    ),
}  # fmt: skip

# "sadak ... toot gayi": both words, not necessarily together.
BROKEN_ROAD = (
    ("sadak", "road", "सड़क", "गली"),
    ("toot", "tut", "tooti", "ukhad", "dhans", "टूट", "उखड़"),
)

# Checked before anything else: these end the call with "dial 112".
EMERGENCY_WORDS = (
    "aag", "aag lagi", "fire", "current laga", "current lag", "karant", "karant laga",
    "bijli ka taar", "taar gira", "taar toota", "tar gira", "live wire", "electric shock",
    "shock laga", "short circuit", "gas leak", "gas leakage", "building gir", "deewar gir",
    "collapse", "collapsed", "electrocuted", "electrocution", "spark", "dhuan", "smoke",
)  # fmt: skip

# Severe injury indicators trigger the urgent 112 guidance. A report of a minor injury by
# itself still follows the normal complaint flow and asks whether ambulance help is needed.
URGENT_INJURY_WORDS = (
    "blood gushing", "gushing blood", "heavy bleeding", "bleeding heavily", "severe bleeding",
    "uncontrolled bleeding", "unconscious", "not breathing", "cannot breathe", "can't breathe",
    "difficulty breathing", "saans nahi aa rahi", "behosh", "bahut khoon beh", "ambulance now",
)  # fmt: skip

INJURY_WORDS = (
    "chot", "chhot", "ghayal", "injured", "injury", "hurt", "gir gaya", "gir gayi",
    "gir gaye", "accident", "haddi", "khoon", "bleeding", "fracture", "hospital",
    "jhatka", "jhatka laga", "shock laga", "चोट", "घायल", "झटका",
)  # fmt: skip
NEGATIONS = ("nahi", "nahin", "nai", "na", "no", "not", "nobody", "none", "never", "koi nahi")

FILLERS = ("matlab", "woh", "wo", "haan toh", "toh", "umm", "um", "uh", "hmm", "achha", "accha")

PLACE_WORDS = (
    "road", "rd", "street", "cross", "main", "circle", "layout", "nagar", "block", "sector",
    "colony", "gali", "lane", "chowk", "bus stop", "metro", "station", "market", "mandir",
    "temple", "school", "hospital", "park", "lake", "signal", "junction", "flyover", "bridge",
    "apartment", "society", "phase", "stage",
)  # fmt: skip


def _phrase_tokens(phrases: tuple[str, ...]) -> list[tuple[str, tuple[str, ...]]]:
    return [(p, tuple(fold(p).split())) for p in phrases]


_CATEGORY = {c: _phrase_tokens(words) for c, words in CATEGORY_WORDS.items()}
_EMERGENCY = _phrase_tokens(EMERGENCY_WORDS)
_URGENT_INJURY = _phrase_tokens(URGENT_INJURY_WORDS)
_INJURY = _phrase_tokens(INJURY_WORDS)
_NEGATIONS = {fold(n) for n in NEGATIONS if " " not in n}
_FILLERS = {fold(f) for f in FILLERS if " " not in f}
_PLACE = _phrase_tokens(PLACE_WORDS)


def _token_eq(a: str, b: str) -> bool:
    if a == b:
        return True
    # Spelling variants ("kacara"/"kacra") for longer words only: short words collide.
    return min(len(a), len(b)) >= 5 and fuzz.ratio(a, b) >= 85


def find(phrases: list[tuple[str, tuple[str, ...]]], toks: list[str]) -> list[tuple[str, int]]:
    """(phrase, token index) for every phrase that occurs as consecutive tokens."""
    hits = []
    for phrase, ptoks in phrases:
        n = len(ptoks)
        for i in range(len(toks) - n + 1):
            if all(_token_eq(toks[i + j], ptoks[j]) for j in range(n)):
                hits.append((phrase, i))
    return hits


_ROAD = {fold(w) for w in BROKEN_ROAD[0]}
_BROKEN = {fold(w) for w in BROKEN_ROAD[1]}


def category_hits(toks: list[str]) -> dict[Category, int]:
    """Category -> number of distinct words that point to it ("street light" counts once)."""
    hits = {c: len({i for _, i in find(words, toks)}) for c, words in _CATEGORY.items()}
    if _ROAD & set(toks) and _BROKEN & set(toks):
        hits[Category.POTHOLE] += 1
    hits = {c: n for c, n in hits.items() if n}
    # "Other" words count only when no specific problem is named ("dog near the drain").
    if Category.OTHER in hits and len(hits) > 1:
        del hits[Category.OTHER]
    # "gutter ka pani" is a drain problem, not water supply.
    if Category.DRAIN in hits and Category.WATER in hits:
        del hits[Category.WATER]
    # "street light" also contains "light"; a pothole "on the road with no light" stays a pothole.
    return hits


def is_emergency(toks: list[str]) -> bool:
    return bool(find(_EMERGENCY, toks)) or (
        injury(toks) is True and bool(find(_URGENT_INJURY, toks))
    )


def injury(toks: list[str]) -> bool | None:
    """True if someone was hurt, False if the caller said nobody was, None if not mentioned."""
    hits = find(_INJURY, toks)
    if not hits:
        return None
    for _, i in hits:
        window = toks[max(0, i - 3) : i + 4]
        if any(t in _NEGATIONS for t in window):
            return False
    return True


def word_count(toks: list[str]) -> int:
    return sum(1 for t in toks if t not in _FILLERS)


def has_place_words(toks: list[str]) -> bool:
    return bool(find(_PLACE, toks))
