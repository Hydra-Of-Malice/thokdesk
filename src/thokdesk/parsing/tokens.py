"""Tokenizer and spelling folds shared by the number, unit and line parsers.

The tokenizer runs on text that has already been through ``normalize`` (lowercase, ASCII digits,
``₹`` glued in front of its number). It splits digit runs from letter runs, so glued forms such as
``2peti``, ``5kg`` and ``x24`` become separate tokens without any special casing.

``fold`` maps spelling variants onto one lookup key: Roman Hinglish is written by ear ("pachees",
"pachchis", "pacchis") and Devanagari is typed with or without nukta and chandrabindu.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# One alternative per token class, tried in order.
_TOKEN_RE = re.compile(
    r"(?P<num>\d{1,3}(?:,\d{2})*,\d{3}(?!\d)|\d+(?:\.\d+)?(?:/[248](?!\d))?)"
    r"|(?P<vfrac>[½¼¾])"
    r"|(?P<rupee>₹)"
    r"|(?P<word>[a-z]+|[ऀ-ॣ०-ॿ‌]+)"
    r"|(?P<nl>\n)"
    r"|(?P<punct>\S)"
)

_VULGAR = {"½": "1/2", "¼": "1/4", "¾": "3/4"}
_NUKTA = "़"
_CHANDRABINDU = "ँ"
_ANUSVARA = "ं"
_ZWNJ = "‌"

# Roman folding rules, applied in order (see ``fold``).
_ROMAN_FOLDS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), repl)
    for pattern, repl in (
        (r"chch|cchh|cch|chh", "ch"),
        (r"aa", "a"),
        (r"ee|ii", "i"),
        (r"oo|uu", "u"),
        (r"w", "v"),
        (r"([a-z])\1+", r"\1"),
    )
)


@dataclass(frozen=True, slots=True)
class Token:
    """One token of normalized text with its character span."""

    kind: str  # "num" | "vfrac" | "rupee" | "word" | "nl" | "punct"
    text: str
    start: int
    end: int

    @property
    def key(self) -> str:
        """Folded lookup key (see ``fold``)."""
        return fold(self.text)

    @property
    def is_word(self) -> bool:
        """True for Latin or Devanagari letter runs."""
        return self.kind == "word"

    @property
    def is_number(self) -> bool:
        """True for digit runs and vulgar fractions."""
        return self.kind in ("num", "vfrac")


def tokenize(text: str) -> list[Token]:
    """Split normalized ``text`` into tokens; whitespace other than newlines is dropped."""
    tokens: list[Token] = []
    for match in _TOKEN_RE.finditer(text):
        kind = match.lastgroup or "punct"
        value = match.group()
        if kind == "vfrac":
            value = _VULGAR[value]
        tokens.append(Token(kind, value, match.start(), match.end()))
    return tokens


def fold(word: str) -> str:
    """Spelling-tolerant key for one word.

    Roman: ``chh/cch -> ch``, long vowels shortened (``aa -> a``, ``ee -> i``, ``oo -> u``),
    ``w -> v`` and doubled letters collapsed, so "pachchees" and "pachis" share a key. A trailing
    ``h`` is kept on purpose: "barah" (12) must not become "bara" (big), and "saath" (60/with)
    must not become "saat" (7).

    Devanagari: NFC, nukta and ZWNJ removed, chandrabindu written as anusvara, so "पाँच" equals
    "पांच" and "डेढ़" equals "डेढ".
    """
    word = unicodedata.normalize("NFC", word).lower()
    if word.isascii():
        for pattern, repl in _ROMAN_FOLDS:
            word = pattern.sub(repl, word)
        return word
    word = unicodedata.normalize("NFD", word)
    word = word.replace(_NUKTA, "").replace(_ZWNJ, "").replace(_CHANDRABINDU, _ANUSVARA)
    return unicodedata.normalize("NFC", word)


def join_tokens(tokens: list[Token]) -> str:
    """Rebuild text from tokens, keeping glued tokens glued ("parle-g", "₹5") and others spaced."""
    parts: list[str] = []
    previous: Token | None = None
    for token in tokens:
        if previous is not None and previous.end != token.start:
            parts.append(" ")
        parts.append(token.text)
        previous = token
    return "".join(parts)
