"""Low-level text helpers shared by parsing, matching and replies.

These are deliberately small, dependency-free and deterministic.
"""

from __future__ import annotations

import re
import unicodedata

from thokdesk.domain.enums import Script

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_EMOJI_RE = re.compile("[\U0001f000-\U0001faff\U00002600-\U000027bf\U0001f900-\U0001f9ff‍️]+")
# Currency words become "₹"; the symbol is then glued in front of its number ("116 rs" -> "₹116").
_RUPEE_WORDS = (
    r"(?<![a-z])(?:rs|inr|rupees?|rupa?ye?|rupaiy[ae]|rupiy[ae]|rupya|rupey)(?![a-z])\.?"
    r"|रुपये|रुपए|रुपया|रुपयों|रूपये|रूपए|रूपया"
)
_RUPEE_WORD_RE = re.compile(
    _RUPEE_WORDS + r"|(?<=\d)\s*रु(?![ऀ-ॣ०-ॿ])\.?|रु\.?(?=\s*\d)", re.IGNORECASE
)
_NUM = r"\d[\d,]*(?:\.\d+)?"
# A currency word right after a number belongs to that number: "5 rupay 2 carton" is ₹5.
_NUM_RUPEE_WORD_RE = re.compile(
    rf"(?<![₹\d.,])({_NUM})\s*(?:{_RUPEE_WORDS}|रु(?![ऀ-ॣ०-ॿ])\.?)", re.IGNORECASE
)
_RUPEE_GLUE_RE = re.compile(r"₹\s+(?=\d)")
_RUPEE_AFTER_RE = re.compile(rf"(?<![₹\d.,])({_NUM})\s*₹(?!\s*\d)")
_SLASH_DASH_RE = re.compile(rf"(?<![₹\d.,])({_NUM})\s*/-")
_PRICED_SLASH_DASH_RE = re.compile(rf"(₹{_NUM})\s*/-")
_DOUBLE_RUPEE_RE = re.compile(rf"(₹{_NUM})\s*₹(?!\s*\d)")
_SPACE_RE = re.compile(r"\s+")


def _is_devanagari(ch: str) -> bool:
    return "ऀ" <= ch <= "ॿ"


def detect_script(text: str) -> Script:
    """Classify the writing system of ``text`` by counting letters (digits/punctuation ignored)."""
    deva = latin = 0
    for ch in text:
        if _is_devanagari(ch):
            deva += 1
        elif ch.isascii() and ch.isalpha():
            latin += 1
    if deva == 0 and latin == 0:
        return Script.UNKNOWN
    if deva and latin:
        share = deva / (deva + latin)
        if share >= 0.8:
            return Script.DEVANAGARI
        if share <= 0.2:
            return Script.LATIN
        return Script.MIXED
    return Script.DEVANAGARI if deva else Script.LATIN


def normalize(text: str) -> str:
    """Canonical form used before any parsing or matching.

    * Unicode NFC, Devanagari digits -> ASCII digits
    * Latin letters lowercased (Devanagari has no case)
    * ``₹``, ``Rs``, ``rupaye``, ``रुपये`` ... -> ``₹`` glued in front of its number, wherever
      the currency was written: "Rs 116", "116 rs" and "116/-" become "₹116", and
      "10 rupay wala" becomes "₹10 wala"; after a number word the "₹" stays a separate
      token ("paanch ₹ wala")
    * emoji removed, whitespace collapsed
    """
    text = unicodedata.normalize("NFC", text)
    text = text.translate(_DEVANAGARI_DIGITS)
    text = _EMOJI_RE.sub(" ", text)
    text = text.lower()
    text = _NUM_RUPEE_WORD_RE.sub(r"₹\1", text)
    text = _RUPEE_WORD_RE.sub(" ₹ ", text)
    text = _PRICED_SLASH_DASH_RE.sub(r"\1", text)
    text = _SLASH_DASH_RE.sub(r"₹\1", text)
    text = _RUPEE_GLUE_RE.sub("₹", text)
    text = _RUPEE_AFTER_RE.sub(r"₹\1", text)
    text = _DOUBLE_RUPEE_RE.sub(r"\1", text)
    return _SPACE_RE.sub(" ", text).strip()


# Ordered rewrite rules for a Hinglish-aware phonetic key. Applied to one ASCII token at a time.
# "C" (upper case) is a placeholder for the "ch" sound, so the c -> k/s rules cannot eat it.
_PHONETIC_RULES: tuple[tuple[str, str], ...] = (
    (r"(?<=[a-z])t(?=u[nr])", "ch"),  # English "-tune/-ture" said "chun/chur": fortune ~ forchun
    (r"ch", "C"),
    (r"ph", "f"),
    (r"w", "v"),
    (r"z", "j"),
    (r"q", "k"),
    (r"ck", "k"),
    (r"c(?=[eiy])", "s"),
    (r"c", "k"),
    (r"x", "ks"),
    (r"sh", "s"),
    (r"ee|ii|ie|ea", "i"),
    (r"oo|uu|ou", "u"),
    (r"aa", "a"),
    (r"(?<=[bdgjkptC])h", ""),  # aspirates: bh/dh/gh/jh/kh/th/chh -> b/d/g/j/k/t/ch
    (r"h\b", ""),  # trailing aspiration: "parleh" ~ "parle"
    (r"([a-zC])\1+", r"\1"),  # collapse doubled letters
    (r"(?<=.)[aeiouy]", ""),  # consonant skeleton: keep the first letter, drop later vowels
    (r"C", "c"),
)
_COMPILED_RULES = tuple((re.compile(p), r) for p, r in _PHONETIC_RULES)
_NOT_ROMAN_RE = re.compile(r"[^a-z0-9]+")


def phonetic_key(text: str) -> str:
    """A coarse sound-alike key for Roman-script Hinglish, e.g. ``"parle ji" == "Parle-G"``.

    Punctuation separates words ("Parle-G" keys like "parle g"), "ch" stays its own sound
    ("forchun" == "fortune", "chai" != "kai"), and Devanagari is dropped: use
    ``devanagari_key`` for that script. Tokens are keyed independently and joined with spaces
    so word order survives.
    """
    ascii_text = _NOT_ROMAN_RE.sub(" ", normalize(text))
    ascii_text = re.sub(r"\bji\b", "g", ascii_text)  # "parle ji" -> "parle g"
    keys = []
    for token in ascii_text.split():
        key = token
        for pattern, repl in _COMPILED_RULES:
            key = pattern.sub(repl, key)
        if key:
            keys.append(key)
    return " ".join(keys)


# Devanagari: vowel signs, nukta, virama, anusvara/chandrabindu/visarga and accents.
_DEVANAGARI_SIGNS_RE = re.compile("[ऀ-ःऺ-ॏ॑-ॗॢॣ]")
_DEVANAGARI_LATER_VOWELS_RE = re.compile("(?<=.)[ऄ-औॠॡ]")
_DEVANAGARI_SOUNDS = str.maketrans({"श": "स", "ष": "स", "ण": "न", "ढ": "ड", "ऱ": "र"})
_DEVANAGARI_WORD_RE = re.compile("[ऀ-ॣ०-ॿ]+")
_DOUBLED_RE = re.compile(r"(.)\1+")


def devanagari_key(text: str) -> str:
    """A consonant-skeleton sound-alike key for Devanagari words (the twin of ``phonetic_key``).

    Vowel signs, nukta, virama and nasal marks are removed, later independent vowels dropped,
    sibilants merged (श/ष -> स), ण -> न and doubled consonants collapsed, so "बिस्कुट" ==
    "बिसकुट", "पारले" == "पार्ले" and "जी" == "जि". Roman letters and digits are ignored.
    """
    keys = []
    for word in _DEVANAGARI_WORD_RE.findall(unicodedata.normalize("NFD", normalize(text))):
        key = _DEVANAGARI_SIGNS_RE.sub("", word)
        key = _DEVANAGARI_LATER_VOWELS_RE.sub("", key).translate(_DEVANAGARI_SOUNDS)
        key = _DOUBLED_RE.sub(r"\1", key)
        if key:
            keys.append(key)
    return " ".join(keys)
