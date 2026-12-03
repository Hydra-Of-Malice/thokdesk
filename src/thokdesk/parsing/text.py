"""Low-level text helpers shared by parsing, matching and replies.

These are deliberately small, dependency-free and deterministic.
"""

from __future__ import annotations

import re
import unicodedata

from thokdesk.domain.enums import Script

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_EMOJI_RE = re.compile(
    "[\U0001f000-\U0001faff\U00002600-\U000027bf\U0001f900-\U0001f9ff‍️]+"
)
_RUPEE_RE = re.compile(r"(?:₹|\brs\.?|\binr\b|\brupa?ye?\b|\brupay\b|\brupees?\b)\s*", re.IGNORECASE)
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
    * ``₹``, ``Rs``, ``rupaye`` ... -> ``₹`` glued to the following number
    * emoji removed, whitespace collapsed
    """
    text = unicodedata.normalize("NFC", text)
    text = text.translate(_DEVANAGARI_DIGITS)
    text = _EMOJI_RE.sub(" ", text)
    text = text.lower()
    text = _RUPEE_RE.sub("₹", text)
    return _SPACE_RE.sub(" ", text).strip()


# Ordered rewrite rules for a Hinglish-aware phonetic key. Applied to ASCII text only.
_PHONETIC_RULES: tuple[tuple[str, str], ...] = (
    (r"[^a-z0-9 ]", ""),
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
    (r"(?<=[bdgjkpt])h", ""),  # aspirates: bh/dh/gh/jh/kh/th -> b/d/g/j/k/t
    (r"h\b", ""),  # trailing aspiration: "parleh" ~ "parle"
    (r"([a-z])\1+", r"\1"),  # collapse doubled letters
    (r"(?<=.)[aeiouy]", ""),  # consonant skeleton: keep the first letter, drop later vowels
)
_COMPILED_RULES = tuple((re.compile(p), r) for p, r in _PHONETIC_RULES)


def phonetic_key(text: str) -> str:
    """A coarse sound-alike key for Roman-script Hinglish, e.g. ``"parle ji" == "parley g"``.

    Devanagari characters are dropped (match those through aliases or transliteration instead).
    Tokens are keyed independently and joined with spaces so word order survives.
    """
    ascii_text = normalize(text)
    ascii_text = re.sub(r"\bji\b", "g", ascii_text)  # "parle ji" -> "parle g"
    keys = []
    for token in ascii_text.split():
        key = token
        for pattern, repl in _COMPILED_RULES:
            key = pattern.sub(repl, key)
        if key:
            keys.append(key)
    return " ".join(keys)
