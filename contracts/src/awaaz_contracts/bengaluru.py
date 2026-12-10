"""Shared Bengaluru place names for speech hints and approximate map points."""

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Area:
    name: str
    lat: float
    lng: float
    aliases: tuple[str, ...] = ()


# Area-level reference points, rounded for display.
# https://geographic.org/streetview/india/karnataka/bangalore/bangalore.html
AREAS = (
    Area(
        "Indiranagar",
        12.978,
        77.639,
        (
            "indira nagar",
            "idnria nagar",
            "இந்திரா நகர்",
            "இந்திராநகர்",
            "ಇಂದಿರಾನಗರ",
            "इंदिरा नगर",
            "इंदिरानगर",
        ),
    ),
    Area(
        "Bellandur",
        12.927,
        77.679,
        (
            "belandur",
            "bellanduru",
            "bellan dur",
            "பெல்லந்தூர்",
            "பெல்லந்துர்",
            "பெல்லந்தூரில்",
            "ಬೆಳ್ಳಂದೂರು",
        ),
    ),
    Area(
        "HSR Layout",
        12.914,
        77.665,
        ("h s r layout", "hsr", "எச் எஸ் ஆர் லேஅவுட்", "எச்எஸ்ஆர் லேஅவுட்", "ಎಚ್ ಎಸ್ ಆರ್ ಲೇಔಟ್", "एचएसआर लेआउट"),
    ),
    Area(
        "Majestic",
        12.978,
        77.573,
        (
            "majestic bus stand",
            "majestic metro station",
            "kempegowda bus station",
            "மெஜஸ்டிக்",
            "மஜெஸ்டிக்",
            "ಮೆಜೆಸ್ಟಿಕ್",
        ),
    ),
    Area(
        "Marathahalli",
        12.956,
        77.701,
        (
            "marathali",
            "marathalli",
            "marthahalli",
            "maratha halli",
            "மாரத்தஹள்ளி",
            "மாரத்தஹல்லி",
            "மாரத்தள்ளி",
            "ಮಾರತಹಳ್ಳಿ",
        ),
    ),
    Area(
        "Koramangala", 12.936, 77.624, ("kora mangala", "கோரமங்கலா", "கோரமங்களா", "ಕೋರಮಂಗಲ", "कोरमंगला")
    ),
    Area("Jayanagar", 12.922, 77.588, ("jaya nagar", "ஜெயநகர்", "ಜಯನಗರ", "जयनगर", "जया नगर")),
    Area(
        "Whitefield", 12.970, 77.750, ("white field", "வைட்ஃபீல்டு", "ஒயிட்ஃபீல்டு", "ವೈಟ್‌ಫೀಲ್ಡ್", "व्हाइटफील्ड")
    ),
    Area("Electronic City", 12.850, 77.670, ("electronics city", "எலக்ட்ரானிக் சிட்டி", "ಎಲೆಕ್ಟ್ರಾನಿಕ್ ಸಿಟಿ")),
    Area("Malleshwaram", 13.003, 77.564, ("malleswaram", "மல்லேஸ்வரம்", "ಮಲ್ಲೇಶ್ವರಂ")),
    Area("BTM Layout", 12.916, 77.610, ("b t m layout", "btm", "பிடிஎம் லேஅவுட்", "ಬಿಟಿಎಂ ಲೇಔಟ್")),
    Area("Hebbal", 13.040, 77.590, ("hebbal flyover", "ஹெப்பால்", "ಹೆಬ್ಬಾಳ")),
    Area(
        "Silk Board",
        12.917,
        77.623,
        ("central silk board", "silk board junction", "சில்க் போர்டு", "ಸಿಲ್ಕ್ ಬೋರ್ಡ್"),
    ),
    Area("MG Road", 12.975, 77.607, ("m g road", "mg road metro", "எம்ஜி ரோடு", "ಎಂ ಜಿ ರಸ್ತೆ")),
)

CITY = r"(?:bengaluru|bangalore|bengalore|benaglore|ಬೆಂಗಳೂರು|பெங்களூர்|பெங்களூரு|बेंगलुरु|बैंगलोर)"
SPEECH_KEYTERMS = ("Bengaluru", "Bangalore", "பெங்களூர்", *(area.name for area in AREAS))


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(
        "".join(
            " " if unicodedata.category(char).startswith("P") else char
            for char in text
            if unicodedata.category(char) != "Cf"
        ).split()
    )


BY_ALIAS = {normalize(alias): area for area in AREAS for alias in (area.name, *area.aliases)}
AREA_PHRASE = re.compile(
    r"(?:^| )("
    + "|".join(re.escape(alias) for alias in sorted(BY_ALIAS, key=len, reverse=True))
    + r")(?= |$)"
)


def match_area(place_text: str) -> Area | None:
    place = normalize(place_text)
    place = re.sub(r"^(?:(?:my|the) )?(?:area|location|landmark) is ", "", place)
    place = re.sub(r"^(?:near|nearby|around|at|in) ", "", place)
    place = re.sub(rf"^{CITY} ", "", place)
    place = re.sub(rf" (?:in )?{CITY}(?: karnataka(?: india)?)?$", "", place)
    place = re.sub(
        r" (?:nearby|area|junction|(?:bus )?stop|metro station|அருகில்|பகுதி)$", "", place
    )
    if area := BY_ALIAS.get(place):
        return area

    # A location answer can include a landmark followed by its area.
    parts = re.split(r" (?:in|near|around|at) ", place)
    if len(parts) == 1 or parts[-1] not in BY_ALIAS:
        return None
    destination = BY_ALIAS[parts[-1]]
    mentioned = {BY_ALIAS[alias] for alias in AREA_PHRASE.findall(place)}
    return destination if mentioned == {destination} else None
