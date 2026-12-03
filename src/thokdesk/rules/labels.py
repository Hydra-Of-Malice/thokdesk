"""Short, button-sized labels for clarification options.

WhatsApp reply-button titles hold at most 20 characters, so every label is fitted to
``RulesPolicy.button_label_max_chars``. Unit words follow the buyer's language; the replies module
may relabel options from ``Clarification.option_values`` if it needs different wording.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal

from thokdesk.domain import Language, Sku, UnitKind

_UNIT_WORDS: dict[Language, dict[UnitKind, str]] = {
    Language.HINGLISH: {
        UnitKind.PIECE: "pcs",
        UnitKind.INNER: "dabba",
        UnitKind.STRIP: "ladi",
        UnitKind.CASE: "peti",
        UnitKind.DOZEN: "darjan",
        UnitKind.GROSS: "gross",
        UnitKind.BAG: "katta",
    },
    Language.HINDI: {
        UnitKind.PIECE: "पीस",
        UnitKind.INNER: "डिब्बा",
        UnitKind.STRIP: "लड़ी",
        UnitKind.CASE: "पेटी",
        UnitKind.DOZEN: "दर्जन",
        UnitKind.GROSS: "ग्रोस",
        UnitKind.BAG: "कट्टा",
    },
    Language.ENGLISH: {
        UnitKind.PIECE: "pcs",
        UnitKind.INNER: "box",
        UnitKind.STRIP: "strip",
        UnitKind.CASE: "case",
        UnitKind.DOZEN: "dozen",
        UnitKind.GROSS: "gross",
        UnitKind.BAG: "bag",
    },
}

_ELLIPSIS = "…"


def unit_word(unit: UnitKind, language: Language) -> str:
    """The trade word for ``unit`` in ``language`` ("peti", "पेटी", "case").

    Units without a trade word (weights, volumes) fall back to the enum value.
    """
    return _UNIT_WORDS[language].get(unit, unit.value)


def format_qty(value: Decimal | int) -> str:
    """Render a quantity without trailing zeros: ``Decimal("2.50")`` -> ``"2.5"``."""
    return format(Decimal(value).normalize(), "f")


def fit_label(text: str, max_chars: int) -> str:
    """Collapse whitespace and cut ``text`` to ``max_chars``, marking a cut with an ellipsis."""
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + _ELLIPSIS


def first_fitting(candidates: list[str], max_chars: int) -> str:
    """The first candidate that fits in ``max_chars``, else the first candidate cut to fit."""
    cleaned = [" ".join(c.split()) for c in candidates if c and c.strip()]
    for candidate in cleaned:
        if len(candidate) <= max_chars:
            return candidate
    return fit_label(cleaned[0], max_chars)


def _name(sku: Sku) -> str:
    return sku.name


def _brand_variant_pack(sku: Sku) -> str:
    return f"{sku.brand} {sku.variant or ''} {sku.pack_size}"


def _brand_variant(sku: Sku) -> str:
    return f"{sku.brand} {sku.variant}" if sku.variant else f"{sku.brand} {sku.pack_size}"


def _variant_pack(sku: Sku) -> str:
    return f"{sku.variant or sku.brand} {sku.pack_size}"


def _brand_pack(sku: Sku) -> str:
    return f"{sku.brand} {sku.pack_size}"


_SKU_FORMATS = (_name, _brand_variant_pack, _brand_variant, _variant_pack, _brand_pack)


def sku_labels(skus: list[Sku], max_chars: int) -> list[str]:
    """Short, distinct names for a set of SKUs offered together as buttons.

    Tries one naming style for the whole set (full name, then brand + variant + pack, and so
    on) and keeps the first style where every label fits and no two labels are equal.
    """
    for style in _SKU_FORMATS:
        labels = [" ".join(style(sku).split()) for sku in skus]
        if all(len(label) <= max_chars for label in labels) and len(set(labels)) == len(labels):
            return labels
    return unique_labels([fit_label(sku.name, max_chars) for sku in skus], max_chars)


def qty_label(qty: Decimal | int, unit: UnitKind, language: Language) -> str:
    """``"2 peti"``, ``"2.5 darjan"``, ``"48 pcs"``."""
    return f"{format_qty(qty)} {unit_word(unit, language)}"


def qty_with_pieces_label(
    qty: Decimal | int, unit: UnitKind, pieces: int, language: Language, max_chars: int
) -> str:
    """``"2 peti (48 pcs)"`` when it fits, else ``"2 peti"``. Pieces are not repeated for PIECE."""
    short = qty_label(qty, unit, language)
    if unit is UnitKind.PIECE:
        return fit_label(short, max_chars)
    full = f"{short} ({qty_label(pieces, UnitKind.PIECE, language)})"
    return first_fitting([full, short], max_chars)


def reading_labels(readings: list[str], max_chars: int) -> list[str]:
    """Short, distinct labels for whole-message readings offered together as buttons.

    A reading that fits is shown whole. A longer one starts at the first word where the
    readings differ ("…aur maggi 2 dabba"), or shows its last words if it ends before that point
    ("…10 wala 1 peti"). Labels that still collide are numbered.
    """
    words = [reading.split() for reading in readings]
    shared = _shared_prefix(words)
    labels: list[str] = []
    for w in words:
        whole = " ".join(w)
        if len(whole) <= max_chars:
            labels.append(whole)
        elif shared == 0:
            labels.append(_head(w, max_chars))
        elif w[shared:]:
            labels.append(_ELLIPSIS + _head(w[shared:], max_chars - 1))
        else:
            labels.append(_ELLIPSIS + _tail(w, max_chars - 1))
    return unique_labels(labels, max_chars)


def _shared_prefix(words: list[list[str]]) -> int:
    """How many leading words all readings share (case-insensitive)."""
    shared = 0
    for column in zip(*words, strict=False):
        if len({word.casefold() for word in column}) != 1:
            break
        shared += 1
    return shared


def _head(words: list[str], max_chars: int) -> str:
    """The leading words that fit in ``max_chars``, with an ellipsis if any were cut."""
    text = " ".join(words)
    if len(text) <= max_chars:
        return text
    kept: list[str] = []
    for word in words:
        if len(" ".join([*kept, word])) > max_chars - 1:
            break
        kept.append(word)
    return " ".join(kept) + _ELLIPSIS if kept else fit_label(words[0], max_chars)


def _tail(words: list[str], max_chars: int) -> str:
    """The trailing words that fit in ``max_chars`` (the end of a long last word if none do)."""
    kept: list[str] = []
    for word in reversed(words):
        if len(" ".join([word, *kept])) > max_chars:
            break
        kept.insert(0, word)
    return " ".join(kept) if kept else words[-1][-max_chars:]


def unique_labels(labels: list[str], max_chars: int) -> list[str]:
    """Make labels distinct (WhatsApp rejects duplicate button titles) by numbering repeats."""
    totals = Counter(labels)
    seen: Counter[str] = Counter()
    result: list[str] = []
    for label in labels:
        if totals[label] == 1:
            result.append(label)
            continue
        seen[label] += 1
        suffix = f" {seen[label]}"
        result.append(label[: max_chars - len(suffix)].rstrip() + suffix)
    return result
