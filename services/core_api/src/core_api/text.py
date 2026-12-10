"""Text helpers shared by understanding and geo: normalise, romanise Devanagari, fold spellings.

Callers mix scripts and spellings ("गड्ढा", "gaddha", "gadda"). Matching works on a folded
Roman form: Devanagari is transliterated, long vowels and common variants are collapsed, and
the final inherent "a" of a word is dropped (Hindi pronounces "सड़क" as "sadak").
"""

import re
import unicodedata

_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri",
    "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e",
}  # fmt: skip
_MATRAS = {
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri",
    "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॉ": "o", "ॅ": "e",
}  # fmt: skip
_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j",
    "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t",
    "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh",
    "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v", "श": "sh", "ष": "sh",
    "स": "s", "ह": "h",
}  # fmt: skip
_NUKTA = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "d", "ढ": "rh", "फ": "f"}
_SIGNS = {"ं": "n", "ँ": "n", "ः": "h"}
_VIRAMA, _NUKTA_SIGN = "्", "़"


def normalize(text: str) -> str:
    """Casefold, NFC, punctuation to spaces, collapse whitespace (keeps every script)."""
    text = unicodedata.normalize("NFC", text).casefold()
    chars = (
        " " if unicodedata.category(c).startswith(("P", "S")) else c
        for c in text
        if unicodedata.category(c) != "Cf"
    )
    return " ".join("".join(chars).split())


def romanize(text: str) -> str:
    """Rough Devanagari -> Roman transliteration; other characters pass through."""
    text = unicodedata.normalize("NFD", text)  # split precomposed nukta letters
    out: list[str] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c in _CONSONANTS:
            roman = _CONSONANTS[c]
            if i + 1 < len(text) and text[i + 1] == _NUKTA_SIGN:
                roman = _NUKTA.get(c, roman)
                i += 1
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if nxt in _MATRAS:
                out.append(roman + _MATRAS[nxt])
                i += 2
                continue
            if nxt == _VIRAMA:
                out.append(roman)
                i += 2
                continue
            # Inherent vowel, dropped at the end of a word (schwa deletion).
            end_of_word = not nxt or not ("ऀ" <= nxt <= "ॿ")
            out.append(roman if end_of_word else roman + "a")
        elif c in _VOWELS:
            out.append(_VOWELS[c])
        elif c in _MATRAS:
            out.append(_MATRAS[c])
        elif c in _SIGNS:
            out.append(_SIGNS[c])
        elif c in (_VIRAMA, _NUKTA_SIGN):
            pass
        elif "०" <= c <= "९":  # Devanagari digits
            out.append(str(ord(c) - 0x966))
        else:
            out.append(c)
        i += 1
    return "".join(out)


_FOLDS = [
    (re.compile(r"aa+"), "a"),
    (re.compile(r"ee+|ii+"), "i"),
    (re.compile(r"oo+|uu+"), "u"),
    (re.compile(r"w"), "v"),
    (re.compile(r"z"), "j"),
    (re.compile(r"ph"), "f"),
    (re.compile(r"q"), "k"),
    (re.compile(r"ck"), "k"),
    (re.compile(r"y\b"), "i"),  # sony -> soni
    (re.compile(r"([bcdfghjklmnprstvy])\1"), r"\1"),  # doubled consonants: gaddha -> gadha
    (re.compile(r"(?<=[bcdfgjklmnprstv])h"), ""),  # aspiration: gadha -> gada, chhota -> cota
]


def fold(text: str) -> str:
    """Normalise, romanise and collapse spelling variants into one comparable form."""
    text = romanize(normalize(text))
    for pattern, repl in _FOLDS:
        text = pattern.sub(repl, text)
    return text


def tokens(text: str) -> list[str]:
    return fold(text).split()
