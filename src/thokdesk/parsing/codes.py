"""Buyer item codes in purchase orders ("MS-0457", "SKU1234", "ITM/0457").

Codes are found in the *original* text because case is the main signal: "MS-0457" is a code,
"coke-500" is a product with a pack size. Their digits must never be read as quantities.
"""

from __future__ import annotations

import re

from thokdesk.parsing.text import normalize
from thokdesk.parsing.units import normalize_unit

_CODE_RE = re.compile(
    r"(?<![\w₹])(?:[A-Z]{1,5}[-/]\d{2,8}(?:[-/][A-Z0-9]{1,6})?|[A-Z]{2,5}\d{3,8})(?![\w])"
)
_NOT_CODE_PREFIXES = frozenset({"x", "qty", "no", "rs", "inr"})


def find_item_codes(text: str) -> list[str]:
    """Item codes in ``text`` as written, in order of appearance."""
    codes = []
    for match in _CODE_RE.finditer(text):
        letters = re.match(r"[A-Z]+", match.group())
        prefix = letters.group().lower() if letters else ""
        if prefix in _NOT_CODE_PREFIXES or normalize_unit(prefix) is not None:
            continue
        codes.append(match.group())
    return codes


def code_spans(text: str, normalized: str) -> list[tuple[int, int]]:
    """Character spans in ``normalized`` (= ``normalize(text)``) covered by item codes."""
    spans = []
    cursor = 0
    for code in find_item_codes(text):
        needle = normalize(code)
        found = normalized.find(needle, cursor)
        if found >= 0:
            spans.append((found, found + len(needle)))
            cursor = found + len(needle)
    return spans
