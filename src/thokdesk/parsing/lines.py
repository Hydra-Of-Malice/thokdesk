"""Split a message into order segments: one per line, list item or joined clause.

Separators: newlines, ";", "।", commas, " / " (chit style), "+", " aur ", " और ", " and ".
Numbered and bulleted list markers ("1.", "2)", "(3)", "-", "•") are removed. Two things are
protected from splitting: digit groups ("1,000", "12,450", "1,00,000") and scheme counts such
as "12+2". Markdown table rows stay whole (their "|" cells are read by ``rule_extract``).
"""

from __future__ import annotations

import re

from thokdesk.parsing.text import normalize
from thokdesk.parsing.tokens import fold, tokenize
from thokdesk.parsing.vocab import PO_HEADER_WORDS, PO_METADATA_KEYS, PO_TOTAL_WORDS

_TABLE_RULE_RE = re.compile(r"^[\s|:=+\-]+$")
_METADATA_RE = re.compile(r"^\s*\|?\s*([^\W\d_][\w .]{0,24}?)\s*[:#]")
_HEADER_SHARE = 0.6
_DOCUMENT_MIN_LINES = 3

_DIGIT_GROUP_RE = re.compile(r"\d{1,3}(?:,\d{2})*,\d{3}(?!\d)|\d{1,3}(?:,\d{3})+(?!\d)")
_SCHEME_RE = re.compile(r"(\d)\s*\+\s*(\d)")
_SCHEME_MARK = ""  # private-use placeholder for a protected "+"
_GROUP_MARK = ""  # private-use placeholder for a thousands comma ("1,460")
_BULLET_RE = re.compile(r"^\s*(?:\(\d{1,2}\)|\d{1,2}[.)](?=\s)|[-*•●▪➤→>]+(?=\s))\s*")
_SEPARATOR_RE = re.compile(
    r"\s*(?:[;।॥,+]|\s/\s|\s(?:aur|and|और)\s)\s*",
    re.IGNORECASE,
)
_ONLY_PUNCT_RE = re.compile(r"^[\W_]*$")


def split_order_lines(text: str) -> list[str]:
    """Split ``text`` into trimmed order segments, dropping empty and punctuation-only ones.

    >>> split_order_lines("1. Parle-G 2 peti\\n2. Maggi 1 peti, Surf 1 dabba aur Lux 12+2")
    ['Parle-G 2 peti', 'Maggi 1 peti', 'Surf 1 dabba', 'Lux 12+2']
    """
    text = _DIGIT_GROUP_RE.sub(lambda match: match.group().replace(",", _GROUP_MARK), text)
    text = _SCHEME_RE.sub(rf"\1{_SCHEME_MARK}\2", text)
    segments: list[str] = []
    for line in text.splitlines():
        line = _BULLET_RE.sub("", line, count=1)
        for part in _SEPARATOR_RE.split(f" {line} "):
            part = part.replace(_SCHEME_MARK, "+").replace(_GROUP_MARK, ",").strip()
            if part and not _ONLY_PUNCT_RE.match(part):
                segments.append(part)
    return segments


def is_document_noise(line: str) -> bool:
    """True for purchase-order lines that are not items.

    Markdown table rules ("|---|---|"), header rows ("Item Code | Description | Qty"), totals
    and "key: value" metadata ("PO No: 4567", "Notes: ...") are skipped. A metadata line is
    never read as an order, even if it contains instruction-like text.
    """
    if _TABLE_RULE_RE.match(line):
        return True
    cells = line.replace("|", " ")
    words = [token.key for token in tokenize(normalize(cells)) if token.is_word]
    if not words:
        return False
    if words[0] in PO_TOTAL_WORDS:
        return True
    metadata = _METADATA_RE.match(line)
    if metadata and fold(metadata.group(1).split()[0]) in PO_METADATA_KEYS:
        return True
    if any(ch.isdigit() for ch in cells) or len(words) < 2:
        return False
    return sum(word in PO_HEADER_WORDS for word in words) / len(words) >= _HEADER_SHARE


def looks_like_document(text: str) -> bool:
    """True for multi-line texts (OCR'd chits, PDF purchase orders, long lists)."""
    return sum(1 for line in text.splitlines() if line.strip()) >= _DOCUMENT_MIN_LINES


def without_document_noise(text: str) -> str:
    """For document-like ``text``, drop ``is_document_noise`` lines; chat text is returned as is.

    A one-line chat such as "payment: kar diya" must keep its meaning, so the filter only
    applies to texts with several lines.
    """
    if not looks_like_document(text):
        return text
    return "\n".join(line for line in text.splitlines() if not is_document_noise(line))
