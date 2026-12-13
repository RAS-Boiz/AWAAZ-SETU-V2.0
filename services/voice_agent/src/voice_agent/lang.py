"""What the agent says, in each language it speaks: Hindi, English, Kannada, Tamil, Telugu.

Hindi and English callers are transcribed as spoken. Kannada, Tamil and Telugu callers are
transcribed straight to English (Saaras "translate" mode), so understanding the complaint and
finding the place work the same for every language; only what the caller hears differs.

The Kannada, Tamil and Telugu lines need a native speaker's check before a public launch.
"""

import re
from dataclasses import dataclass, field

from awaaz_contracts.models import CallbackReason, Category

HINDI, ENGLISH, KANNADA, TAMIL, TELUGU = "hi-IN", "en-IN", "kn-IN", "ta-IN", "te-IN"
LANGUAGES = (KANNADA, HINDI, ENGLISH, TAMIL, TELUGU)  # menu order: Kannada 1 ... Telugu 5
DEFAULT_LANGUAGE = HINDI
# Spoken as transcribed; the others are transcribed to English.
TRANSCRIBED_AS_SPOKEN = {HINDI, ENGLISH}

LOCATION_DETAIL_PROMPTS = {
    ENGLISH: "Which nearby road, junction, building or bus stop is it by? The area is {area}. "
    "If you only know the area, say so.",
    HINDI: "इस इलाके में पास की सड़क, चौराहा, इमारत या बस स्टॉप बताइए। इलाका {area} है। "
    "अगर आपको सिर्फ इलाका पता है, तो वही बताइए।",
    KANNADA: "ಈ ಪ್ರದೇಶದಲ್ಲಿ ಹತ್ತಿರದ ರಸ್ತೆ, ಜಂಕ್ಷನ್, ಕಟ್ಟಡ ಅಥವಾ ಬಸ್ ನಿಲ್ದಾಣವನ್ನು ತಿಳಿಸಿ. "
    "ಪ್ರದೇಶ {area}. ಈ ಪ್ರದೇಶ ಮಾತ್ರ ಗೊತ್ತಿದ್ದರೆ ಅದನ್ನೇ ಹೇಳಿ.",
    TAMIL: "இந்தப் பகுதியில் அருகிலுள்ள சாலை, சந்திப்பு, கட்டிடம் அல்லது பேருந்து நிறுத்தத்தைச் சொல்லுங்கள். "
    "பகுதி {area}. பகுதி மட்டும் தெரிந்தால் அதையே சொல்லுங்கள்.",
    TELUGU: "ఈ ప్రాంతంలో దగ్గరలోని రోడ్డు, కూడలి, భవనం లేదా బస్ స్టాప్ చెప్పండి. "
    "ప్రాంతం {area}. ప్రాంతం మాత్రమే తెలిస్తే అదే చెప్పండి.",
}


def location_detail_prompt(lang: str, area: str) -> str:
    return LOCATION_DETAIL_PROMPTS.get(lang, LOCATION_DETAIL_PROMPTS[HINDI]).format(area=area)


# Asked again while the place is not yet an exact spot on the map (at most 6 place questions).
PLACE_CLARIFY_PROMPTS = {
    ENGLISH: "I could not find that exact spot on the map yet. Please tell me a nearby shop, "
    "school, temple, bus stop, or the name of the road.",
    HINDI: "मुझे नक्शे पर वह सही जगह अभी नहीं मिली। कृपया पास की कोई दुकान, स्कूल, मंदिर, "
    "बस स्टॉप या सड़क का नाम बताइए।",
    KANNADA: "ನಕ್ಷೆಯಲ್ಲಿ ಆ ನಿಖರ ಸ್ಥಳ ಇನ್ನೂ ಸಿಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಹತ್ತಿರದ ಅಂಗಡಿ, ಶಾಲೆ, ದೇವಸ್ಥಾನ, "
    "ಬಸ್ ನಿಲ್ದಾಣ ಅಥವಾ ರಸ್ತೆಯ ಹೆಸರು ತಿಳಿಸಿ.",
    TAMIL: "வரைபடத்தில் அந்த சரியான இடம் இன்னும் கிடைக்கவில்லை. அருகிலுள்ள கடை, பள்ளி, கோயில், "
    "பேருந்து நிறுத்தம் அல்லது சாலையின் பெயரைச் சொல்லுங்கள்.",
    TELUGU: "మ్యాప్‌లో ఆ ఖచ్చితమైన స్థలం ఇంకా దొరకలేదు. దయచేసి దగ్గరలోని దుకాణం, పాఠశాల, గుడి, "
    "బస్ స్టాప్ లేదా రోడ్డు పేరు చెప్పండి.",
}

# Said once when the place asks run out: the complaint is still filed, for an officer to place.
PLACE_UNCLEAR_TEXTS = {
    ENGLISH: "I could not find the exact spot on the map. Our officer will call you back to "
    "find the place.",
    HINDI: "मैं नक्शे पर सही जगह नहीं ढूँढ पाया। जगह जानने के लिए हमारे अधिकारी आपको वापस कॉल करेंगे।",
    KANNADA: "ನಕ್ಷೆಯಲ್ಲಿ ನಿಖರ ಸ್ಥಳವನ್ನು ಹುಡುಕಲು ನನಗೆ ಆಗಲಿಲ್ಲ. ಸ್ಥಳ ತಿಳಿಯಲು ನಮ್ಮ ಅಧಿಕಾರಿ ನಿಮಗೆ ಮರಳಿ ಕರೆ ಮಾಡುತ್ತಾರೆ.",
    TAMIL: "வரைபடத்தில் சரியான இடத்தைக் கண்டுபிடிக்க முடியவில்லை. இடத்தை அறிய எங்கள் அதிகாரி "
    "உங்களைத் திரும்ப அழைப்பார்.",
    TELUGU: "మ్యాప్‌లో ఖచ్చితమైన స్థలాన్ని కనుగొనలేకపోయాను. స్థలం తెలుసుకోవడానికి మా అధికారి మీకు తిరిగి కాల్ చేస్తారు.",
}

# Asked as soon as a spot is found: the caller says whether it is right before anything else.
PLACE_CHECK_PROMPTS = {
    ENGLISH: "Is the problem near {name}? If yes, press 1 or say yes. If not, press 2 or say no.",
    HINDI: "क्या समस्या {name} के पास है? हाँ तो 1 दबाइए या हाँ बोलिए। नहीं तो 2 दबाइए या नहीं बोलिए।",
    KANNADA: "ಸಮಸ್ಯೆ {name} ಹತ್ತಿರ ಇದೆಯೇ? ಹೌದು ಎಂದರೆ 1 ಒತ್ತಿ ಅಥವಾ ಹೌದು ಎನ್ನಿ. ಇಲ್ಲ ಎಂದರೆ 2 ಒತ್ತಿ ಅಥವಾ ಇಲ್ಲ ಎನ್ನಿ.",
    TAMIL: "பிரச்சனை {name} அருகில் உள்ளதா? ஆம் என்றால் 1 அழுத்தவும் அல்லது ஆம் என்று "
    "சொல்லவும். இல்லை என்றால் 2 அழுத்தவும் அல்லது இல்லை என்று சொல்லவும்.",
    TELUGU: "సమస్య {name} దగ్గర ఉందా? అవును అయితే 1 నొక్కండి లేదా అవును అని చెప్పండి. కాదు "
    "అయితే 2 నొక్కండి లేదా కాదు అని చెప్పండి.",
}


def place_clarify_prompt(lang: str) -> str:
    return PLACE_CLARIFY_PROMPTS.get(lang, PLACE_CLARIFY_PROMPTS[HINDI])


# Noisy or unclear lines (hearing.py). Each is followed by the question again.
UNCLEAR_TEXTS = {
    ENGLISH: "Sorry, the line is not clear. Please say that again, a little slowly. ",
    HINDI: "माफ़ कीजिए, लाइन साफ़ नहीं है। कृपया फिर से, थोड़ा धीरे बोलिए। ",
    KANNADA: "ಕ್ಷಮಿಸಿ, ಲೈನ್ ಸ್ಪಷ್ಟವಾಗಿಲ್ಲ. ದಯವಿಟ್ಟು ಮತ್ತೆ, ಸ್ವಲ್ಪ ನಿಧಾನವಾಗಿ ಹೇಳಿ. ",
    TAMIL: "மன்னிக்கவும், லைன் தெளிவாக இல்லை. தயவுசெய்து மீண்டும், கொஞ்சம் மெதுவாகச் சொல்லுங்கள். ",
    TELUGU: "క్షమించండి, లైన్ స్పష్టంగా లేదు. దయచేసి మళ్ళీ, కొంచెం నెమ్మదిగా చెప్పండి. ",
}
KEYPAD_ONLY_TEXTS = {
    ENGLISH: "The line is not clear, so please use the keypad. ",
    HINDI: "लाइन साफ़ नहीं है, इसलिए कृपया फ़ोन के बटन दबाइए। ",
    KANNADA: "ಲೈನ್ ಸ್ಪಷ್ಟವಾಗಿಲ್ಲ, ದಯವಿಟ್ಟು ಫೋನ್‌ನ ಬಟನ್ ಒತ್ತಿ. ",
    TAMIL: "லைன் தெளிவாக இல்லை, தயவுசெய்து போனின் எண்களை அழுத்துங்கள். ",
    TELUGU: "లైన్ స్పష్టంగా లేదు, దయచేసి ఫోన్ బటన్ నొక్కండి. ",
}
LINE_CHECK_TEXTS = {
    ENGLISH: "Yes, I can hear you. ",
    HINDI: "जी, मैं आपको सुन रहा हूँ। ",
    KANNADA: "ಹೌದು, ನಿಮ್ಮ ಮಾತು ಕೇಳಿಸುತ್ತಿದೆ. ",
    TAMIL: "ஆம், நீங்கள் பேசுவது கேட்கிறது. ",
    TELUGU: "అవును, మీ మాట వినిపిస్తోంది. ",
}
HOLD_TEXTS = {
    ENGLISH: "Sure, take your time. Speak whenever you are ready.",
    HINDI: "ज़रूर, आराम से। जब तैयार हों, तब बोलिए।",
    KANNADA: "ಖಂಡಿತ, ನಿಧಾನವಾಗಿ. ಸಿದ್ಧರಾದಾಗ ಮಾತನಾಡಿ.",
    TAMIL: "நிச்சயமாக, நேரம் எடுத்துக்கொள்ளுங்கள். தயாரானதும் பேசுங்கள்.",
    TELUGU: "తప్పకుండా, నిదానంగా. సిద్ధమైనప్పుడు మాట్లాడండి.",
}


def unclear_text(lang: str) -> str:
    return UNCLEAR_TEXTS.get(lang, UNCLEAR_TEXTS[HINDI])


def keypad_only_text(lang: str) -> str:
    return KEYPAD_ONLY_TEXTS.get(lang, KEYPAD_ONLY_TEXTS[HINDI])


def line_check_text(lang: str) -> str:
    return LINE_CHECK_TEXTS.get(lang, LINE_CHECK_TEXTS[HINDI])


def hold_text(lang: str) -> str:
    return HOLD_TEXTS.get(lang, HOLD_TEXTS[HINDI])


def place_unclear_text(lang: str) -> str:
    return PLACE_UNCLEAR_TEXTS.get(lang, PLACE_UNCLEAR_TEXTS[HINDI])


def place_check_prompt(lang: str, name: str) -> str:
    return PLACE_CHECK_PROMPTS.get(lang, PLACE_CHECK_PROMPTS[HINDI]).format(name=name)


def supported(lang: str | None) -> str | None:
    """The supported language for a code like "kn-IN" or "kn", else None."""
    if not lang:
        return None
    base = lang.split("-")[0].lower()
    return next((code for code in LANGUAGES if code.startswith(base + "-")), None)


# Unicode block of each Indian language's script.
_SCRIPTS = {
    HINDI: ("ऀ", "ॿ"),
    KANNADA: ("ಀ", "೿"),
    TAMIL: ("஀", "௿"),
    TELUGU: ("ఀ", "౿"),
}


_HINGLISH = {
    "aap", "aapka", "aapki", "hai", "hain", "kar", "rahe", "raha", "rahi", "mein", "ka", "ki",
    "ko", "nahi", "nahin", "kya", "kahan", "kripya", "batayein", "bataiye", "haan", "ji",
    "gaddha", "sadak", "paani", "pani", "logon", "chot", "lagi", "hone", "ek", "par",
}  # fmt: skip


def in_script(text: str, lang: str) -> bool:
    """Written in `lang`'s script? Guards AI-worded lines that drift into another language
    (asked for Kannada, a model once answered in Hindi). Place names in English letters are
    fine inside a Kannada sentence, so for Indian languages only non-Latin letters count."""
    letters = [c for c in text if c.isalpha()]
    latin = [c for c in letters if c.isascii()]
    if lang == ENGLISH:
        # Hindi in English letters ("Aap ... kar rahe hain") passed the letter check once.
        words = set(re.findall(r"[a-z]+", text.casefold()))
        return bool(letters) and len(latin) >= 0.9 * len(letters) and len(words & _HINGLISH) < 2
    low, high = _SCRIPTS.get(lang, _SCRIPTS[HINDI])
    native = [c for c in letters if not c.isascii()]
    ours = sum(low <= c <= high for c in native)
    return ours > 0 and ours >= 0.9 * len(native)


def text_language(lang: str) -> str:
    """The language of what speech-to-text returns for a caller speaking `lang`."""
    return lang if lang in TRANSCRIBED_AS_SPOKEN else ENGLISH


# The language menu at the start of an intake call: each line in its own language.
LANGUAGE_MENU: list[tuple[str, str]] = [
    (KANNADA, "ನಮಸ್ಕಾರ, ಆವಾಜ್ ಸೇತುಗೆ ಸ್ವಾಗತ. ಕನ್ನಡಕ್ಕಾಗಿ 1 ಒತ್ತಿ."),
    (HINDI, "हिंदी के लिए 2 दबाइए।"),
    (ENGLISH, "For English, press 3."),
    (TAMIL, "தமிழுக்கு 4 அழுத்தவும்."),
    (TELUGU, "తెలుగు కోసం 5 నొక్కండి."),
]
# A caller may say the language instead of pressing a key.
LANGUAGE_NAMES: dict[str, tuple[str, ...]] = {
    KANNADA: ("kannada", "kannad", "ಕನ್ನಡ", "कन्नड़", "कन्नड", "கன்னடம்", "కన్నడ"),
    HINDI: ("hindi", "हिंदी", "हिन्दी", "ಹಿಂದಿ", "இந்தி", "హిందీ"),
    ENGLISH: ("english", "angrezi", "इंग्लिश", "अंग्रेज़ी", "अंग्रेजी", "ಇಂಗ್ಲಿಷ್", "ஆங்கிலம்", "ఇంగ్లీష్"),
    TAMIL: ("tamil", "தமிழ்", "तमिल", "ತಮಿಳು", "తమిళం"),
    TELUGU: ("telugu", "తెలుగు", "तेलुगु", "ತೆಲುಗು", "தெலுங்கு"),
}  # fmt: skip


@dataclass(frozen=True)
class Prompts:
    """Every line of the intake and verify conversations in one language."""

    GREETING: str
    ASK_ISSUE: str
    CATEGORY_MENU: str
    ASK_LOCATION: str
    ASK_INJURY: str
    NOT_HEARD: str
    NOT_UNDERSTOOD: str
    ONE_SECOND: str
    EMERGENCY: str
    WHICH_WRONG: str
    FIX_ISSUE: str
    FIX_LOCATION: str
    CONFIRM_KEYS: str
    CHANGE: str
    CONFIRM_AGAIN: str
    CALLBACK: str
    CANCELLED: str
    FAILED: str
    callback_intro: dict[CallbackReason, str]
    categories: dict[Category, str]
    departments: dict[str, str]  # routing department (core_api SEED) -> as callers hear it
    digits: list[str]
    ticket_prefix: str  # "AS" spoken letter by letter
    # Templates (str.format).
    duplicate: str  # {count}
    filed: str
    routed: str  # {department}
    deadline: str  # {within}
    hours: str  # {n}
    days: str  # {n}
    ticket: str  # {spoken}
    emergency_filed: str  # {spoken}
    recorded: str  # {spoken}
    thanks: str
    readback: str  # {category} {place}
    near: str  # {name}
    in_area: str  # {name}
    place_said: str  # {text}
    no_place: str
    injured: str
    choice: str  # {name} {i}
    choices: str  # {options}
    # Verify calls.
    v_repeat: str
    v_not_heard: str
    v_thanks_fixed: str
    v_thanks_not_fixed: str
    v_later: str
    v_error: str
    v_department: str  # when the ticket has no department
    ASK_AMBULANCE: str = (
        "Would you like me to mark that ambulance assistance is needed? "
        "Press 1 for yes or 2 for no. "
        "Awaaz Setu cannot dispatch an ambulance. For immediate help, call 112."
    )
    REPLAY_OPTIONS: str = (
        "To hear your complaint and ticket number again, press 1. To finish, press 2."
    )
    REPLAY_INVALID: str = "Please press 1 to hear it again, or 2 to finish."
    lang: str = field(default=HINDI)


_REASONS = (
    CallbackReason.NOT_UNDERSTOOD,
    CallbackReason.SILENCE,
    CallbackReason.CORRECTIONS,
    CallbackReason.SYSTEM_ERROR,
    CallbackReason.TOO_LONG,
    CallbackReason.PLACE_UNCLEAR,
    CallbackReason.NOISY_LINE,
)
_CATEGORIES = (
    Category.POTHOLE,
    Category.WATER,
    Category.GARBAGE,
    Category.STREETLIGHT,
    Category.DRAIN,
    Category.OTHER,
)
_DEPARTMENTS = (
    "Roads",
    "Water Supply (BWSSB)",
    "Solid Waste Management",
    "Electrical",
    "Storm Water Drains",
    "Grievance Cell",
)


def _by(keys: tuple[object, ...], values: tuple[str, ...]) -> dict:  # type: ignore[type-arg]
    assert len(keys) == len(values)
    return dict(zip(keys, values, strict=True))


HI = Prompts(
    lang=HINDI,
    GREETING="नमस्ते, आवाज़ सेतु में आपका स्वागत है। कृपया अपनी समस्या बताइए, और बताइए कि वह कहाँ है।",
    ASK_ISSUE="कृपया बताइए, क्या समस्या है? जैसे सड़क में गड्ढा, पानी, कचरा, स्ट्रीट लाइट या नाली।",
    CATEGORY_MENU=(
        "कृपया बटन दबाकर बताइए। सड़क में गड्ढे के लिए 1, पानी के लिए 2, कचरे के लिए 3, "
        "स्ट्रीट लाइट के लिए 4, नाली के लिए 5, और किसी दूसरी समस्या के लिए 6 दबाइए।"
    ),
    ASK_LOCATION="यह समस्या कहाँ है? पास की कोई जानी-मानी जगह बताइए, जैसे कोई सिग्नल, मंदिर या बस स्टॉप।",
    ASK_INJURY=(
        "क्या इस समस्या की वजह से किसी को चोट लगी है? "
        "हाँ के लिए 1 दबाइए, नहीं के लिए 2 दबाइए, या बोलकर बताइए।"
    ),
    NOT_HEARD="माफ़ कीजिए, मुझे आपकी आवाज़ नहीं आई। ",
    NOT_UNDERSTOOD="माफ़ कीजिए, मैं ठीक से समझ नहीं पाया। ",
    ONE_SECOND="एक सेकंड।",
    EMERGENCY="यह आपातकाल है। तुरंत 112 पर कॉल कीजिए। हम आपकी शिकायत अभी दर्ज कर रहे हैं।",
    WHICH_WRONG=(
        "क्या गलत है, जगह या शिकायत? जगह के लिए 1 दबाइए, शिकायत के लिए 2 दबाइए, रद्द करने के लिए 3 दबाइए।"
    ),
    FIX_ISSUE="ठीक है। आपकी समस्या क्या है? फिर से बताइए।",
    FIX_LOCATION="ठीक है। यह समस्या कहाँ है? पास की कोई जानी-मानी जगह फिर से बताइए।",
    CONFIRM_KEYS="अगर यह सही है, तो 1 दबाइए या हाँ बोलिए। ",
    CHANGE="बदलने के लिए 2 दबाइए।",
    CONFIRM_AGAIN="सही है तो 1 दबाइए। ",
    CALLBACK="हमारा कर्मचारी 30 मिनट में आपको कॉल करेगा। ",
    CANCELLED="ठीक है, आपकी शिकायत दर्ज नहीं की गई है। धन्यवाद।",
    FAILED=(
        "माफ़ कीजिए, तकनीकी समस्या के कारण आपकी शिकायत दर्ज नहीं हो पाई। कृपया थोड़ी देर बाद फिर से कॉल करें।"
    ),
    callback_intro=_by(
        _REASONS,
        (
            "माफ़ कीजिए, मैं आपकी पूरी बात समझ नहीं पाया। ",
            "माफ़ कीजिए, मुझे आपकी आवाज़ नहीं आ रही है। ",
            "माफ़ कीजिए, मैं आपकी शिकायत ठीक से दर्ज नहीं कर पाया। ",
            "माफ़ कीजिए, अभी हमारे सिस्टम में दिक्कत है। ",
            "माफ़ कीजिए, कॉल बहुत लंबी हो गई है। ",
            "माफ़ कीजिए, मैं नक्शे पर सही जगह नहीं ढूँढ पाया। ",
            "माफ़ कीजिए, लाइन साफ़ नहीं है। ",
        ),
    ),
    categories=_by(
        _CATEGORIES,
        ("सड़क में गड्ढा", "पानी की समस्या", "कचरा", "स्ट्रीट लाइट खराब", "नाली की समस्या", "अन्य समस्या"),
    ),
    departments=_by(
        _DEPARTMENTS,
        (
            "सड़क विभाग",
            "जल आपूर्ति विभाग",
            "कचरा प्रबंधन विभाग",
            "बिजली विभाग",
            "नाला विभाग",
            "शिकायत विभाग",
        ),
    ),
    digits=["शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ"],
    ticket_prefix="ए एस",
    duplicate=(
        "यह समस्या पहले से दर्ज है, और आपकी शिकायत उसमें जोड़ दी गई है। "
        "अब तक {count} लोगों ने इसकी शिकायत की है। "
    ),
    filed="आपकी शिकायत दर्ज हो गई है। ",
    routed="यह शिकायत {department} को भेजी गई है। ",
    deadline="इसे {within} हल किया जाना है। ",
    hours="{n} घंटे के अंदर",
    days="{n} दिन के अंदर",
    ticket="आपका टिकट नंबर है: {spoken}। फिर से: {spoken}। धन्यवाद।",
    emergency_filed=(
        "आपकी आपातकालीन शिकायत दर्ज हो गई है। टिकट नंबर है: {spoken}। "
        "अगर किसी की जान को खतरा है, तो अभी 112 पर कॉल कीजिए। धन्यवाद।"
    ),
    recorded="आपकी बात रिकॉर्ड हो गई है, टिकट नंबर है: {spoken}। ",
    thanks="धन्यवाद।",
    readback="मैंने आपकी शिकायत ऐसे समझी है: {category}, {place}। ",
    near="{name} के पास",
    in_area="{name} इलाके में",
    place_said="जगह: {text}",
    no_place="जगह नहीं बताई गई",
    injured="किसी को चोट लगी है। ",
    choice="{name} के लिए {i} दबाइए।",
    choices="आप कौन सी जगह की बात कर रहे हैं? {options} इनमें से कोई नहीं, तो 0 दबाइए।",
    v_repeat="माफ़ कीजिए, मैं समझ नहीं पाया। ",
    v_not_heard="माफ़ कीजिए, मुझे आपकी आवाज़ सुनाई नहीं दी। ",
    v_thanks_fixed="धन्यवाद, आपकी पुष्टि दर्ज हो गई है। नमस्ते।",
    v_thanks_not_fixed=(
        "धन्यवाद, यह बताने के लिए। आपकी शिकायत फिर से खोल दी गई है, "
        "और अधिकारी को इसकी सूचना दे दी गई है। नमस्ते।"
    ),
    v_later="कोई बात नहीं, हम आपको बाद में फिर से कॉल करेंगे। नमस्ते।",
    v_error="माफ़ कीजिए, अभी आपका जवाब दर्ज नहीं हो पाया। हम आपको बाद में फिर से कॉल करेंगे। नमस्ते।",
    v_department="विभाग",
    ASK_AMBULANCE=(
        "क्या आप चाहते हैं कि हम एम्बुलेंस सहायता की आवश्यकता दर्ज करें? हाँ के लिए 1, नहीं के लिए 2 दबाएँ। "
        "आवाज़ सेतु एम्बुलेंस नहीं भेज सकता। तुरंत मदद के लिए 112 पर कॉल करें।"
    ),
    REPLAY_OPTIONS="शिकायत और टिकट नंबर फिर से सुनने के लिए 1 दबाएँ। समाप्त करने के लिए 2 दबाएँ।",
    REPLAY_INVALID="फिर से सुनने के लिए 1, समाप्त करने के लिए 2 दबाएँ।",
)

EN = Prompts(
    lang=ENGLISH,
    GREETING="Hello, welcome to Awaaz Setu. Please tell us your problem, and where it is.",
    ASK_ISSUE=(
        "Please tell me, what is the problem? For example a pothole, water, garbage, "
        "a streetlight or a drain."
    ),
    CATEGORY_MENU=(
        "Please use the keypad. Press 1 for a pothole, 2 for water, 3 for garbage, "
        "4 for a streetlight, 5 for a drain, and 6 for any other problem."
    ),
    ASK_LOCATION=(
        "Where is this problem? Tell me a well-known place nearby, like a signal, "
        "a temple or a bus stop."
    ),
    ASK_INJURY=(
        "Has anyone been hurt because of this problem? Press 1 for yes, 2 for no, or just say it."
    ),
    NOT_HEARD="Sorry, I could not hear you. ",
    NOT_UNDERSTOOD="Sorry, I did not quite understand. ",
    ONE_SECOND="One second.",
    EMERGENCY=(
        "This is an emergency. Please call 112 right now. We are registering your complaint "
        "immediately."
    ),
    WHICH_WRONG=(
        "What is wrong, the place or the complaint? Press 1 for the place, 2 for the complaint, "
        "or 3 to cancel."
    ),
    FIX_ISSUE="Okay. Please tell me your problem again.",
    FIX_LOCATION="Okay. Where is this problem? Please tell me a well-known place nearby again.",
    CONFIRM_KEYS="If this is correct, press 1 or say yes. ",
    CHANGE="To change it, press 2.",
    CONFIRM_AGAIN="If it is correct, press 1. ",
    CALLBACK="Our staff will call you within 30 minutes. ",
    CANCELLED="Okay, your complaint has not been registered. Thank you.",
    FAILED=(
        "Sorry, because of a technical problem your complaint could not be registered. "
        "Please call again after some time."
    ),
    callback_intro=_by(
        _REASONS,
        (
            "Sorry, I could not understand everything you said. ",
            "Sorry, I cannot hear you. ",
            "Sorry, I could not register your complaint correctly. ",
            "Sorry, our system is having a problem right now. ",
            "Sorry, this call has become too long. ",
            "Sorry, I could not find the exact place on the map. ",
            "Sorry, the line is not clear. ",
        ),
    ),
    categories=_by(
        _CATEGORIES,
        (
            "a pothole on the road",
            "a water problem",
            "garbage",
            "a streetlight not working",
            "a drain problem",
            "another problem",
        ),
    ),
    departments=_by(
        _DEPARTMENTS,
        (
            "Roads Department",
            "Water Supply Department",
            "Solid Waste Management Department",
            "Electrical Department",
            "Storm Water Drains Department",
            "Grievance Cell",
        ),
    ),
    digits=["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"],
    ticket_prefix="A S",
    duplicate=(
        "This problem is already registered, and your complaint has been added to it. "
        "So far {count} people have reported it. "
    ),
    filed="Your complaint has been registered. ",
    routed="It has been sent to the {department}. ",
    deadline="It is due to be fixed within {within}. ",
    hours="{n} hours",
    days="{n} days",
    ticket="Your ticket number is: {spoken}. Once more: {spoken}. Thank you.",
    emergency_filed=(
        "Your emergency complaint has been registered. The ticket number is: {spoken}. "
        "If anyone's life is in danger, call 112 now. Thank you."
    ),
    recorded="What you said has been recorded. The ticket number is: {spoken}. ",
    thanks="Thank you.",
    readback="I have understood your complaint as: {category}, {place}. ",
    near="near {name}",
    in_area="in the {name} area",
    place_said="place: {text}",
    no_place="no place given",
    injured="Someone has been hurt. ",
    choice="For {name}, press {i}.",
    choices="Which place do you mean? {options} If it is none of these, press 0.",
    v_repeat="Sorry, I did not understand. ",
    v_not_heard="Sorry, I could not hear you. ",
    v_thanks_fixed="Thank you, your confirmation has been recorded. Goodbye.",
    v_thanks_not_fixed=(
        "Thank you for telling us. Your complaint has been reopened, and the officer has been "
        "informed. Goodbye."
    ),
    v_later="No problem, we will call you again later. Goodbye.",
    v_error=(
        "Sorry, we could not record your answer right now. We will call you again later. Goodbye."
    ),
    v_department="the department",
)

KN = Prompts(
    lang=KANNADA,
    GREETING="ನಮಸ್ಕಾರ, ಆವಾಜ್ ಸೇತುಗೆ ಸ್ವಾಗತ. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಸಮಸ್ಯೆ ಏನು ಮತ್ತು ಅದು ಎಲ್ಲಿದೆ ಎಂದು ತಿಳಿಸಿ.",
    ASK_ISSUE="ದಯವಿಟ್ಟು ತಿಳಿಸಿ, ಸಮಸ್ಯೆ ಏನು? ಉದಾಹರಣೆಗೆ ರಸ್ತೆ ಗುಂಡಿ, ನೀರು, ಕಸ, ಬೀದಿ ದೀಪ ಅಥವಾ ಚರಂಡಿ.",
    CATEGORY_MENU=(
        "ದಯವಿಟ್ಟು ಬಟನ್ ಒತ್ತಿ ತಿಳಿಸಿ. ರಸ್ತೆ ಗುಂಡಿಗೆ 1, ನೀರಿಗೆ 2, ಕಸಕ್ಕೆ 3, ಬೀದಿ ದೀಪಕ್ಕೆ 4, ಚರಂಡಿಗೆ 5, ಬೇರೆ ಯಾವುದೇ ಸಮಸ್ಯೆಗೆ 6 ಒತ್ತಿ."
    ),
    ASK_LOCATION=("ಈ ಸಮಸ್ಯೆ ಎಲ್ಲಿದೆ? ಹತ್ತಿರದ ಯಾವುದಾದರೂ ಪ್ರಸಿದ್ಧ ಸ್ಥಳ ತಿಳಿಸಿ, ಉದಾಹರಣೆಗೆ ಸಿಗ್ನಲ್, ದೇವಸ್ಥಾನ ಅಥವಾ ಬಸ್ ನಿಲ್ದಾಣ."),
    ASK_INJURY=("ಈ ಸಮಸ್ಯೆಯಿಂದ ಯಾರಿಗಾದರೂ ಗಾಯವಾಗಿದೆಯೇ? ಹೌದು ಎಂದಾದರೆ 1, ಇಲ್ಲ ಎಂದಾದರೆ 2 ಒತ್ತಿ, ಅಥವಾ ಹೇಳಿ."),
    NOT_HEARD="ಕ್ಷಮಿಸಿ, ನಿಮ್ಮ ಧ್ವನಿ ಕೇಳಿಸಲಿಲ್ಲ. ",
    NOT_UNDERSTOOD="ಕ್ಷಮಿಸಿ, ನನಗೆ ಸರಿಯಾಗಿ ಅರ್ಥವಾಗಲಿಲ್ಲ. ",
    ONE_SECOND="ಒಂದು ಕ್ಷಣ.",
    EMERGENCY="ಇದು ತುರ್ತು ಪರಿಸ್ಥಿತಿ. ಈಗಲೇ 112 ಗೆ ಕರೆ ಮಾಡಿ. ನಿಮ್ಮ ದೂರನ್ನು ನಾವು ಈಗಲೇ ದಾಖಲಿಸುತ್ತಿದ್ದೇವೆ.",
    WHICH_WRONG="ಯಾವುದು ತಪ್ಪಾಗಿದೆ, ಸ್ಥಳವೋ ಅಥವಾ ದೂರೋ? ಸ್ಥಳಕ್ಕೆ 1, ದೂರಿಗೆ 2, ರದ್ದು ಮಾಡಲು 3 ಒತ್ತಿ.",
    FIX_ISSUE="ಸರಿ. ನಿಮ್ಮ ಸಮಸ್ಯೆ ಏನು? ಮತ್ತೊಮ್ಮೆ ತಿಳಿಸಿ.",
    FIX_LOCATION="ಸರಿ. ಈ ಸಮಸ್ಯೆ ಎಲ್ಲಿದೆ? ಹತ್ತಿರದ ಪ್ರಸಿದ್ಧ ಸ್ಥಳವನ್ನು ಮತ್ತೊಮ್ಮೆ ತಿಳಿಸಿ.",
    CONFIRM_KEYS="ಇದು ಸರಿಯಾಗಿದ್ದರೆ, 1 ಒತ್ತಿ ಅಥವಾ ಹೌದು ಎನ್ನಿ. ",
    CHANGE="ಬದಲಾಯಿಸಲು 2 ಒತ್ತಿ.",
    CONFIRM_AGAIN="ಸರಿಯಾಗಿದ್ದರೆ 1 ಒತ್ತಿ. ",
    CALLBACK="ನಮ್ಮ ಸಿಬ್ಬಂದಿ 30 ನಿಮಿಷಗಳಲ್ಲಿ ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತಾರೆ. ",
    CANCELLED="ಸರಿ, ನಿಮ್ಮ ದೂರು ದಾಖಲಾಗಿಲ್ಲ. ಧನ್ಯವಾದಗಳು.",
    FAILED=("ಕ್ಷಮಿಸಿ, ತಾಂತ್ರಿಕ ಸಮಸ್ಯೆಯಿಂದ ನಿಮ್ಮ ದೂರು ದಾಖಲಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಮತ್ತೆ ಕರೆ ಮಾಡಿ."),
    callback_intro=_by(
        _REASONS,
        (
            "ಕ್ಷಮಿಸಿ, ನೀವು ಹೇಳಿದ್ದು ನನಗೆ ಪೂರ್ತಿಯಾಗಿ ಅರ್ಥವಾಗಲಿಲ್ಲ. ",
            "ಕ್ಷಮಿಸಿ, ನಿಮ್ಮ ಧ್ವನಿ ಕೇಳಿಸುತ್ತಿಲ್ಲ. ",
            "ಕ್ಷಮಿಸಿ, ನಿಮ್ಮ ದೂರನ್ನು ಸರಿಯಾಗಿ ದಾಖಲಿಸಲು ಆಗಲಿಲ್ಲ. ",
            "ಕ್ಷಮಿಸಿ, ಈಗ ನಮ್ಮ ವ್ಯವಸ್ಥೆಯಲ್ಲಿ ತೊಂದರೆ ಇದೆ. ",
            "ಕ್ಷಮಿಸಿ, ಕರೆ ತುಂಬಾ ದೀರ್ಘವಾಗಿದೆ. ",
            "ಕ್ಷಮಿಸಿ, ನಕ್ಷೆಯಲ್ಲಿ ನಿಖರ ಸ್ಥಳ ಸಿಗಲಿಲ್ಲ. ",
            "ಕ್ಷಮಿಸಿ, ಲೈನ್ ಸ್ಪಷ್ಟವಾಗಿಲ್ಲ. ",
        ),
    ),
    categories=_by(
        _CATEGORIES,
        ("ರಸ್ತೆ ಗುಂಡಿ", "ನೀರಿನ ಸಮಸ್ಯೆ", "ಕಸ", "ಬೀದಿ ದೀಪ ಕೆಟ್ಟಿದೆ", "ಚರಂಡಿ ಸಮಸ್ಯೆ", "ಬೇರೆ ಸಮಸ್ಯೆ"),
    ),
    departments=_by(
        _DEPARTMENTS,
        (
            "ರಸ್ತೆ ವಿಭಾಗ",
            "ನೀರು ಸರಬರಾಜು ವಿಭಾಗ",
            "ಘನತ್ಯಾಜ್ಯ ನಿರ್ವಹಣಾ ವಿಭಾಗ",
            "ವಿದ್ಯುತ್ ವಿಭಾಗ",
            "ಮಳೆನೀರು ಚರಂಡಿ ವಿಭಾಗ",
            "ದೂರು ವಿಭಾಗ",
        ),
    ),
    digits=["ಸೊನ್ನೆ", "ಒಂದು", "ಎರಡು", "ಮೂರು", "ನಾಲ್ಕು", "ಐದು", "ಆರು", "ಏಳು", "ಎಂಟು", "ಒಂಬತ್ತು"],
    ticket_prefix="ಎ ಎಸ್",
    duplicate=(
        "ಈ ಸಮಸ್ಯೆ ಈಗಾಗಲೇ ದಾಖಲಾಗಿದೆ, ನಿಮ್ಮ ದೂರನ್ನು ಅದಕ್ಕೆ ಸೇರಿಸಲಾಗಿದೆ. ಇಲ್ಲಿಯವರೆಗೆ {count} ಜನರು ಈ ಬಗ್ಗೆ ದೂರು ನೀಡಿದ್ದಾರೆ. "
    ),
    filed="ನಿಮ್ಮ ದೂರು ದಾಖಲಾಗಿದೆ. ",
    routed="ಈ ದೂರನ್ನು {department}ಕ್ಕೆ ಕಳುಹಿಸಲಾಗಿದೆ. ",
    deadline="ಇದನ್ನು {within} ಪರಿಹರಿಸಲಾಗುವುದು. ",
    hours="{n} ಗಂಟೆಗಳೊಳಗೆ",
    days="{n} ದಿನಗಳೊಳಗೆ",
    ticket="ನಿಮ್ಮ ಟಿಕೆಟ್ ಸಂಖ್ಯೆ: {spoken}. ಮತ್ತೊಮ್ಮೆ: {spoken}. ಧನ್ಯವಾದಗಳು.",
    emergency_filed=(
        "ನಿಮ್ಮ ತುರ್ತು ದೂರು ದಾಖಲಾಗಿದೆ. ಟಿಕೆಟ್ ಸಂಖ್ಯೆ: {spoken}. "
        "ಯಾರದಾದರೂ ಜೀವಕ್ಕೆ ಅಪಾಯವಿದ್ದರೆ, ಈಗಲೇ 112 ಗೆ ಕರೆ ಮಾಡಿ. ಧನ್ಯವಾದಗಳು."
    ),
    recorded="ನೀವು ಹೇಳಿದ್ದನ್ನು ದಾಖಲಿಸಲಾಗಿದೆ, ಟಿಕೆಟ್ ಸಂಖ್ಯೆ: {spoken}. ",
    thanks="ಧನ್ಯವಾದಗಳು.",
    readback="ನಿಮ್ಮ ದೂರನ್ನು ನಾನು ಹೀಗೆ ಅರ್ಥಮಾಡಿಕೊಂಡಿದ್ದೇನೆ: {category}, {place}. ",
    near="{name} ಹತ್ತಿರ",
    in_area="{name} ಪ್ರದೇಶದಲ್ಲಿ",
    place_said="ಸ್ಥಳ: {text}",
    no_place="ಸ್ಥಳ ತಿಳಿಸಿಲ್ಲ",
    injured="ಯಾರಿಗೋ ಗಾಯವಾಗಿದೆ. ",
    choice="{name} ಗೆ {i} ಒತ್ತಿ.",
    choices="ನೀವು ಯಾವ ಸ್ಥಳದ ಬಗ್ಗೆ ಹೇಳುತ್ತಿದ್ದೀರಿ? {options} ಇವುಗಳಲ್ಲಿ ಯಾವುದೂ ಅಲ್ಲದಿದ್ದರೆ, 0 ಒತ್ತಿ.",
    v_repeat="ಕ್ಷಮಿಸಿ, ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ. ",
    v_not_heard="ಕ್ಷಮಿಸಿ, ನಿಮ್ಮ ಧ್ವನಿ ಕೇಳಿಸಲಿಲ್ಲ. ",
    v_thanks_fixed="ಧನ್ಯವಾದಗಳು, ನಿಮ್ಮ ದೃಢೀಕರಣ ದಾಖಲಾಗಿದೆ. ನಮಸ್ಕಾರ.",
    v_thanks_not_fixed=("ತಿಳಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ದೂರನ್ನು ಮತ್ತೆ ತೆರೆಯಲಾಗಿದೆ, ಮತ್ತು ಅಧಿಕಾರಿಗೆ ತಿಳಿಸಲಾಗಿದೆ. ನಮಸ್ಕಾರ."),
    v_later="ಪರವಾಗಿಲ್ಲ, ನಾವು ನಿಮಗೆ ನಂತರ ಮತ್ತೆ ಕರೆ ಮಾಡುತ್ತೇವೆ. ನಮಸ್ಕಾರ.",
    v_error=("ಕ್ಷಮಿಸಿ, ಈಗ ನಿಮ್ಮ ಉತ್ತರ ದಾಖಲಾಗಲಿಲ್ಲ. ನಾವು ನಿಮಗೆ ನಂತರ ಮತ್ತೆ ಕರೆ ಮಾಡುತ್ತೇವೆ. ನಮಸ್ಕಾರ."),
    v_department="ವಿಭಾಗ",
    ASK_AMBULANCE=(
        "ಆಂಬ್ಯುಲೆನ್ಸ್ ಸಹಾಯ ಬೇಕೆಂದು ದಾಖಲಿಸಬೇಕೇ? ಹೌದಾದರೆ 1, ಇಲ್ಲವಾದರೆ 2 ಒತ್ತಿ. "
        "ಆವಾಜ್ ಸೇತು ಆಂಬ್ಯುಲೆನ್ಸ್ ಕಳುಹಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. ತಕ್ಷಣದ ಸಹಾಯಕ್ಕೆ 112 ಕರೆ ಮಾಡಿ."
    ),
    REPLAY_OPTIONS="ದೂರು ಮತ್ತು ಟಿಕೆಟ್ ಸಂಖ್ಯೆಯನ್ನು ಮತ್ತೆ ಕೇಳಲು 1 ಒತ್ತಿ. ಮುಗಿಸಲು 2 ಒತ್ತಿ.",
    REPLAY_INVALID="ಮತ್ತೆ ಕೇಳಲು 1 ಅಥವಾ ಮುಗಿಸಲು 2 ಒತ್ತಿ.",
)

TA = Prompts(
    lang=TAMIL,
    GREETING=(
        "வணக்கம், ஆவாஸ் சேதுவுக்கு வரவேற்கிறோம். உங்கள் பிரச்சனை என்ன, அது எங்கே இருக்கிறது என்று சொல்லுங்கள்."
    ),
    ASK_ISSUE=(
        "தயவுசெய்து சொல்லுங்கள், என்ன பிரச்சனை? உதாரணமாக சாலையில் பள்ளம், தண்ணீர், குப்பை, தெரு விளக்கு அல்லது சாக்கடை."
    ),
    CATEGORY_MENU=(
        "தயவுசெய்து பட்டனை அழுத்திச் சொல்லுங்கள். சாலை பள்ளத்திற்கு 1, தண்ணீருக்கு 2, "
        "குப்பைக்கு 3, தெரு விளக்கிற்கு 4, சாக்கடைக்கு 5, வேறு ஏதேனும் பிரச்சனைக்கு 6 அழுத்தவும்."
    ),
    ASK_LOCATION=(
        "இந்தப் பிரச்சனை எங்கே இருக்கிறது? அருகிலுள்ள ஏதேனும் பிரபலமான இடத்தைச் சொல்லுங்கள், "
        "உதாரணமாக சிக்னல், கோயில் அல்லது பேருந்து நிறுத்தம்."
    ),
    ASK_INJURY=(
        "இந்தப் பிரச்சனையால் யாருக்காவது காயம் ஏற்பட்டதா? ஆம் என்றால் 1, இல்லை என்றால் 2 அழுத்தவும், அல்லது சொல்லுங்கள்."
    ),
    NOT_HEARD="மன்னிக்கவும், உங்கள் குரல் கேட்கவில்லை. ",
    NOT_UNDERSTOOD="மன்னிக்கவும், எனக்குச் சரியாகப் புரியவில்லை. ",
    ONE_SECOND="ஒரு நொடி.",
    EMERGENCY=("இது அவசர நிலை. உடனே 112 க்கு அழைக்கவும். உங்கள் புகாரை நாங்கள் இப்போதே பதிவு செய்கிறோம்."),
    WHICH_WRONG="எது தவறு, இடமா அல்லது புகாரா? இடத்திற்கு 1, புகாருக்கு 2, ரத்து செய்ய 3 அழுத்தவும்.",
    FIX_ISSUE="சரி. உங்கள் பிரச்சனை என்ன? மீண்டும் சொல்லுங்கள்.",
    FIX_LOCATION="சரி. இந்தப் பிரச்சனை எங்கே இருக்கிறது? அருகிலுள்ள பிரபலமான இடத்தை மீண்டும் சொல்லுங்கள்.",
    CONFIRM_KEYS="இது சரி என்றால், 1 அழுத்தவும் அல்லது ஆம் என்று சொல்லுங்கள். ",
    CHANGE="மாற்ற 2 அழுத்தவும்.",
    CONFIRM_AGAIN="சரி என்றால் 1 அழுத்தவும். ",
    CALLBACK="எங்கள் ஊழியர் 30 நிமிடங்களில் உங்களை அழைப்பார். ",
    CANCELLED="சரி, உங்கள் புகார் பதிவு செய்யப்படவில்லை. நன்றி.",
    FAILED=(
        "மன்னிக்கவும், தொழில்நுட்பக் கோளாறு காரணமாக உங்கள் புகாரைப் பதிவு செய்ய முடியவில்லை. "
        "சிறிது நேரம் கழித்து மீண்டும் அழைக்கவும்."
    ),
    callback_intro=_by(
        _REASONS,
        (
            "மன்னிக்கவும், நீங்கள் சொன்னது எனக்கு முழுமையாகப் புரியவில்லை. ",
            "மன்னிக்கவும், உங்கள் குரல் கேட்கவில்லை. ",
            "மன்னிக்கவும், உங்கள் புகாரைச் சரியாகப் பதிவு செய்ய முடியவில்லை. ",
            "மன்னிக்கவும், இப்போது எங்கள் அமைப்பில் சிக்கல் உள்ளது. ",
            "மன்னிக்கவும், அழைப்பு மிக நீளமாகிவிட்டது. ",
            "மன்னிக்கவும், வரைபடத்தில் சரியான இடம் கிடைக்கவில்லை. ",
            "மன்னிக்கவும், லைன் தெளிவாக இல்லை. ",
        ),
    ),
    categories=_by(
        _CATEGORIES,
        (
            "சாலையில் பள்ளம்",
            "தண்ணீர் பிரச்சனை",
            "குப்பை",
            "தெரு விளக்கு எரியவில்லை",
            "சாக்கடை பிரச்சனை",
            "வேறு பிரச்சனை",
        ),
    ),
    departments=_by(
        _DEPARTMENTS,
        (
            "சாலைத் துறை",
            "குடிநீர் வழங்கல் துறை",
            "திடக்கழிவு மேலாண்மைத் துறை",
            "மின்சாரத் துறை",
            "மழைநீர் வடிகால் துறை",
            "புகார் பிரிவு",
        ),
    ),
    digits=[
        "பூஜ்ஜியம்",
        "ஒன்று",
        "இரண்டு",
        "மூன்று",
        "நான்கு",
        "ஐந்து",
        "ஆறு",
        "ஏழு",
        "எட்டு",
        "ஒன்பது",
    ],  # fmt: skip
    ticket_prefix="ஏ எஸ்",
    duplicate=(
        "இந்தப் பிரச்சனை ஏற்கனவே பதிவு செய்யப்பட்டுள்ளது, உங்கள் புகார் அதில் சேர்க்கப்பட்டுள்ளது. "
        "இதுவரை {count} பேர் இதைப் பற்றி புகார் அளித்துள்ளனர். "
    ),
    filed="உங்கள் புகார் பதிவு செய்யப்பட்டது. ",
    routed="இந்தப் புகார் {department}க்கு அனுப்பப்பட்டுள்ளது. ",
    deadline="இது {within} சரிசெய்யப்பட வேண்டும். ",
    hours="{n} மணி நேரத்திற்குள்",
    days="{n} நாட்களுக்குள்",
    ticket="உங்கள் டிக்கெட் எண்: {spoken}. மீண்டும்: {spoken}. நன்றி.",
    emergency_filed=(
        "உங்கள் அவசரப் புகார் பதிவு செய்யப்பட்டது. டிக்கெட் எண்: {spoken}. "
        "யாருடைய உயிருக்காவது ஆபத்து இருந்தால், உடனே 112 க்கு அழைக்கவும். நன்றி."
    ),
    recorded="நீங்கள் சொன்னது பதிவு செய்யப்பட்டது, டிக்கெட் எண்: {spoken}. ",
    thanks="நன்றி.",
    readback="உங்கள் புகாரை நான் இப்படிப் புரிந்துகொண்டேன்: {category}, {place}. ",
    near="{name} அருகில்",
    in_area="{name} பகுதியில்",
    place_said="இடம்: {text}",
    no_place="இடம் சொல்லப்படவில்லை",
    injured="ஒருவருக்குக் காயம் ஏற்பட்டுள்ளது. ",
    choice="{name} க்கு {i} அழுத்தவும்.",
    choices="நீங்கள் எந்த இடத்தைச் சொல்கிறீர்கள்? {options} இவற்றில் எதுவும் இல்லை என்றால், 0 அழுத்தவும்.",
    v_repeat="மன்னிக்கவும், எனக்குப் புரியவில்லை. ",
    v_not_heard="மன்னிக்கவும், உங்கள் குரல் கேட்கவில்லை. ",
    v_thanks_fixed="நன்றி, உங்கள் உறுதிப்படுத்தல் பதிவு செய்யப்பட்டது. வணக்கம்.",
    v_thanks_not_fixed=(
        "சொன்னதற்கு நன்றி. உங்கள் புகார் மீண்டும் திறக்கப்பட்டது, அதிகாரிக்குத் தெரிவிக்கப்பட்டுள்ளது. வணக்கம்."
    ),
    v_later="பரவாயில்லை, நாங்கள் உங்களைப் பிறகு மீண்டும் அழைக்கிறோம். வணக்கம்.",
    v_error=(
        "மன்னிக்கவும், இப்போது உங்கள் பதிலைப் பதிவு செய்ய முடியவில்லை. "
        "நாங்கள் உங்களைப் பிறகு மீண்டும் அழைக்கிறோம். வணக்கம்."
    ),
    v_department="துறை",
    ASK_AMBULANCE=(
        "ஆம்புலன்ஸ் உதவி தேவை என்று பதிவு செய்யவா? ஆம் என்றால் 1, இல்லை என்றால் 2 அழுத்தவும். "
        "ஆவாஸ் சேது ஆம்புலன்ஸை அனுப்ப முடியாது. உடனடி உதவிக்கு 112-ஐ அழைக்கவும்."
    ),
    REPLAY_OPTIONS="புகாரையும் டிக்கெட் எண்ணையும் மீண்டும் கேட்க 1 அழுத்தவும். முடிக்க 2 அழுத்தவும்.",
    REPLAY_INVALID="மீண்டும் கேட்க 1 அல்லது முடிக்க 2 அழுத்தவும்.",
)

TE = Prompts(
    lang=TELUGU,
    GREETING="నమస్కారం, ఆవాజ్ సేతుకు స్వాగతం. దయచేసి మీ సమస్య ఏమిటి, అది ఎక్కడ ఉందో చెప్పండి.",
    ASK_ISSUE=("దయచేసి చెప్పండి, సమస్య ఏమిటి? ఉదాహరణకు రోడ్డుపై గుంత, నీరు, చెత్త, వీధి దీపం లేదా డ్రైనేజీ."),
    CATEGORY_MENU=(
        "దయచేసి బటన్ నొక్కి చెప్పండి. రోడ్డు గుంతకు 1, నీటికి 2, చెత్తకు 3, వీధి దీపానికి 4, "
        "డ్రైనేజీకి 5, ఇంకేదైనా సమస్యకు 6 నొక్కండి."
    ),
    ASK_LOCATION=("ఈ సమస్య ఎక్కడ ఉంది? దగ్గరలో ఉన్న ఏదైనా ప్రసిద్ధ ప్రదేశం చెప్పండి, ఉదాహరణకు సిగ్నల్, గుడి లేదా బస్ స్టాప్."),
    ASK_INJURY=("ఈ సమస్య వల్ల ఎవరికైనా గాయం అయిందా? అవును అయితే 1, కాదు అయితే 2 నొక్కండి, లేదా చెప్పండి."),
    NOT_HEARD="క్షమించండి, మీ గొంతు వినిపించలేదు. ",
    NOT_UNDERSTOOD="క్షమించండి, నాకు సరిగ్గా అర్థం కాలేదు. ",
    ONE_SECOND="ఒక్క క్షణం.",
    EMERGENCY=("ఇది అత్యవసర పరిస్థితి. వెంటనే 112 కి కాల్ చేయండి. మేము మీ ఫిర్యాదును ఇప్పుడే నమోదు చేస్తున్నాము."),
    WHICH_WRONG=("ఏది తప్పు, ప్రదేశమా లేక ఫిర్యాదా? ప్రదేశానికి 1, ఫిర్యాదుకు 2, రద్దు చేయడానికి 3 నొక్కండి."),
    FIX_ISSUE="సరే. మీ సమస్య ఏమిటి? మళ్ళీ చెప్పండి.",
    FIX_LOCATION="సరే. ఈ సమస్య ఎక్కడ ఉంది? దగ్గరలో ఉన్న ప్రసిద్ధ ప్రదేశాన్ని మళ్ళీ చెప్పండి.",
    CONFIRM_KEYS="ఇది సరైనదైతే, 1 నొక్కండి లేదా అవును అని చెప్పండి. ",
    CHANGE="మార్చడానికి 2 నొక్కండి.",
    CONFIRM_AGAIN="సరైనదైతే 1 నొక్కండి. ",
    CALLBACK="మా సిబ్బంది 30 నిమిషాల్లో మీకు కాల్ చేస్తారు. ",
    CANCELLED="సరే, మీ ఫిర్యాదు నమోదు కాలేదు. ధన్యవాదాలు.",
    FAILED=("క్షమించండి, సాంకేతిక సమస్య వల్ల మీ ఫిర్యాదు నమోదు కాలేదు. దయచేసి కొంత సమయం తర్వాత మళ్ళీ కాల్ చేయండి."),
    callback_intro=_by(
        _REASONS,
        (
            "క్షమించండి, మీరు చెప్పింది నాకు పూర్తిగా అర్థం కాలేదు. ",
            "క్షమించండి, మీ గొంతు వినిపించడం లేదు. ",
            "క్షమించండి, మీ ఫిర్యాదును సరిగ్గా నమోదు చేయలేకపోయాను. ",
            "క్షమించండి, ప్రస్తుతం మా వ్యవస్థలో సమస్య ఉంది. ",
            "క్షమించండి, కాల్ చాలా పొడవుగా అయింది. ",
            "క్షమించండి, మ్యాప్‌లో ఖచ్చితమైన స్థలం దొరకలేదు. ",
            "క్షమించండి, లైన్ స్పష్టంగా లేదు. ",
        ),
    ),
    categories=_by(
        _CATEGORIES,
        (
            "రోడ్డుపై గుంత",
            "నీటి సమస్య",
            "చెత్త",
            "వీధి దీపం పనిచేయడం లేదు",
            "డ్రైనేజీ సమస్య",
            "ఇతర సమస్య",
        ),
    ),
    departments=_by(
        _DEPARTMENTS,
        (
            "రోడ్ల విభాగం",
            "నీటి సరఫరా విభాగం",
            "ఘన వ్యర్థాల నిర్వహణ విభాగం",
            "విద్యుత్ విభాగం",
            "వర్షపు నీటి కాలువల విభాగం",
            "ఫిర్యాదుల విభాగం",
        ),
    ),
    digits=["సున్నా", "ఒకటి", "రెండు", "మూడు", "నాలుగు", "ఐదు", "ఆరు", "ఏడు", "ఎనిమిది", "తొమ్మిది"],
    ticket_prefix="ఏ ఎస్",
    duplicate=(
        "ఈ సమస్య ఇప్పటికే నమోదైంది, మీ ఫిర్యాదును దానికి జోడించాము. ఇప్పటివరకు {count} మంది దీని గురించి ఫిర్యాదు చేశారు. "
    ),
    filed="మీ ఫిర్యాదు నమోదైంది. ",
    routed="ఈ ఫిర్యాదును పంపిన విభాగం: {department}. ",
    deadline="దీనిని {within} పరిష్కరించాలి. ",
    hours="{n} గంటల్లోపు",
    days="{n} రోజుల్లోపు",
    ticket="మీ టికెట్ నంబర్: {spoken}. మళ్ళీ: {spoken}. ధన్యవాదాలు.",
    emergency_filed=(
        "మీ అత్యవసర ఫిర్యాదు నమోదైంది. టికెట్ నంబర్: {spoken}. "
        "ఎవరి ప్రాణానికైనా ప్రమాదం ఉంటే, వెంటనే 112 కి కాల్ చేయండి. ధన్యవాదాలు."
    ),
    recorded="మీరు చెప్పింది నమోదు చేశాము, టికెట్ నంబర్: {spoken}. ",
    thanks="ధన్యవాదాలు.",
    readback="మీ ఫిర్యాదును నేను ఇలా అర్థం చేసుకున్నాను: {category}, {place}. ",
    near="{name} దగ్గర",
    in_area="{name} ప్రాంతంలో",
    place_said="ప్రదేశం: {text}",
    no_place="ప్రదేశం చెప్పలేదు",
    injured="ఎవరికో గాయం అయింది. ",
    choice="{name} కోసం {i} నొక్కండి.",
    choices="మీరు ఏ ప్రదేశం గురించి చెబుతున్నారు? {options} వీటిలో ఏదీ కాకపోతే, 0 నొక్కండి.",
    v_repeat="క్షమించండి, నాకు అర్థం కాలేదు. ",
    v_not_heard="క్షమించండి, మీ గొంతు వినిపించలేదు. ",
    v_thanks_fixed="ధన్యవాదాలు, మీ నిర్ధారణ నమోదైంది. నమస్కారం.",
    v_thanks_not_fixed=("చెప్పినందుకు ధన్యవాదాలు. మీ ఫిర్యాదును మళ్ళీ తెరిచాము, అధికారికి తెలియజేశాము. నమస్కారం."),
    v_later="పర్వాలేదు, మేము మీకు తర్వాత మళ్ళీ కాల్ చేస్తాము. నమస్కారం.",
    v_error=("క్షమించండి, ఇప్పుడు మీ సమాధానాన్ని నమోదు చేయలేకపోయాము. మేము మీకు తర్వాత మళ్ళీ కాల్ చేస్తాము. నమస్కారం."),
    v_department="విభాగం",
    ASK_AMBULANCE=(
        "అంబులెన్స్ సహాయం అవసరమని నమోదు చేయాలా? అవును అయితే 1, కాదు అయితే 2 నొక్కండి. "
        "ఆవాజ్ సేతు అంబులెన్స్‌ను పంపలేదు. తక్షణ సహాయం కోసం 112కు కాల్ చేయండి."
    ),
    REPLAY_OPTIONS="ఫిర్యాదు మరియు టికెట్ నంబర్ మళ్లీ వినడానికి 1 నొక్కండి. ముగించడానికి 2 నొక్కండి.",
    REPLAY_INVALID="మళ్లీ వినడానికి 1 లేదా ముగించడానికి 2 నొక్కండి.",
)

PROMPTS: dict[str, Prompts] = {p.lang: p for p in (HI, EN, KN, TA, TE)}


def prompts(lang: str | None) -> Prompts:
    return PROMPTS.get(supported(lang) or DEFAULT_LANGUAGE, HI)
