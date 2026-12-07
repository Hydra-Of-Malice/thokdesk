"""Clarification questions: what to ask instead of guessing, with button-sized options.

Option labels are display text (at most ``RulesPolicy.button_label_max_chars``); option values
are machine values the pipeline applies to the line when the buyer taps:

=========== ==============================================================================
kind        option_values
=========== ==============================================================================
sku         SKU ids (set ``sku_id`` and mark the match MATCHED)
unit        ``UnitKind`` values, ``"case"``, ``"piece"`` (set ``unit``)
quantity    a quantity in the line's unit, ``"5"``, ``"1.5"`` (set ``qty_in_unit``)
asr         ``"<line_no>|<qty>|<unit>"``, the current reading (set ``qty_in_unit`` and ``unit``)
asr         ``"reading:<key>"`` for an order-level question: a whole-message reading from
            ``DecisionContext.readings`` (re-read the order from that reading)
duplicate   ``"new"`` or ``"duplicate"``
=========== ==============================================================================

Quantity options are always whole or exact quantities of the line's unit, so applying one can
never produce a fractional piece count.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from decimal import Decimal

from thokdesk.domain import (
    Clarification,
    Language,
    Order,
    OrderLine,
    PurchaseHistoryItem,
    Sku,
    UnitKind,
)
from thokdesk.rules.labels import (
    fit_label,
    format_qty,
    qty_with_pieces_label,
    reading_labels,
    sku_labels,
    unique_labels,
)
from thokdesk.rules.policy import RulesPolicy
from thokdesk.rules.quantities import QuantityIssue

_UNIT_ORDER = (UnitKind.CASE, UnitKind.INNER, UnitKind.STRIP, UnitKind.PIECE)

READING_VALUE_PREFIX = "reading:"
"""Option values of a whole-message reading question are ``"reading:<key>"``."""

_DUPLICATE_OPTIONS: dict[Language, tuple[str, str]] = {
    Language.HINGLISH: ("Naya order", "Pehle wala hi"),
    Language.HINDI: ("नया ऑर्डर", "पहले वाला ही"),
    Language.ENGLISH: ("New order", "Same as before"),
}


def sku_question(
    line: OrderLine, skus: dict[str, Sku], *, with_candidates: bool, policy: RulesPolicy
) -> Clarification:
    """Ask which product was meant. Candidates are offered only with ``with_candidates`` (an
    ambiguous or uncertain match), and only those with at least ``policy.min_option_share``."""
    ids: list[str] = []
    if with_candidates and line.match is not None:
        ranked = sorted(line.match.candidates, key=lambda c: c.score, reverse=True)
        for candidate in ranked:
            if candidate.score < policy.min_option_share:
                break
            if candidate.sku_id in skus and candidate.sku_id not in ids:
                ids.append(candidate.sku_id)
    ids = ids[: policy.max_clarification_options]
    return pack_question(line, [skus[i] for i in ids], policy)


def pack_question(line: OrderLine, options: Sequence[Sku], policy: RulesPolicy) -> Clarification:
    """Ask which of the known catalogue options the buyer meant."""
    options = options[: policy.max_clarification_options]
    labels = sku_labels(options, policy.button_label_max_chars)
    return Clarification(
        line_no=line.line_no,
        kind="sku",
        heard_text=line.draft.raw_text,
        options=labels,
        option_values=[sku.sku_id for sku in options],
    )


def unit_question(
    line: OrderLine, sku: Sku, language: Language, policy: RulesPolicy
) -> Clarification:
    """Ask which unit was meant, offering the units this SKU sells in (largest first)."""
    qty = line.qty_in_unit if line.qty_in_unit is not None else 1
    labels: list[str] = []
    values: list[str] = []
    for unit in _UNIT_ORDER:
        per_unit = sku.pieces_per(unit)
        if per_unit is None:
            continue
        pieces = qty * per_unit
        if pieces != int(pieces):
            continue  # this unit would give a fractional piece count
        labels.append(
            qty_with_pieces_label(qty, unit, int(pieces), language, policy.button_label_max_chars)
        )
        values.append(unit.value)
    keep = policy.max_clarification_options
    return Clarification(
        line_no=line.line_no,
        kind="unit",
        heard_text=line.draft.raw_text,
        options=unique_labels(labels[:keep], policy.button_label_max_chars),
        option_values=values[:keep],
    )


def quantity_question(
    line: OrderLine,
    sku: Sku,
    issue: QuantityIssue,
    usual: PurchaseHistoryItem | None,
    language: Language,
    policy: RulesPolicy,
) -> Clarification:
    """Ask for a usable quantity, offering quantities in the line's unit.

    A fractional piece count offers the whole units either side (1.5 peti of a 25-piece case:
    1 or 2 peti). A missing quantity offers the shop's usual quantity, rounded to whole units,
    when the unit and the history are known. Otherwise the question has no options.
    """
    unit = line.unit
    per_unit = sku.pieces_per(unit) if unit is not None else None
    qtys: list[int] = []
    if unit is not None and per_unit is not None:
        if issue.exact_pieces is not None and line.qty_in_unit is not None:
            bounds = (math.floor(line.qty_in_unit), math.ceil(line.qty_in_unit))
            qtys = [q for q in bounds if q > 0]
        elif usual is not None and usual.median_qty_pieces > 0:
            qtys = [_whole_units_near(usual.median_qty_pieces, per_unit)]
    return Clarification(
        line_no=line.line_no,
        kind=issue.kind,
        heard_text=line.draft.raw_text,
        options=_qty_options(qtys, unit, per_unit, language, policy),
        option_values=[format_qty(q) for q in qtys],
    )


def anomaly_question(
    line: OrderLine,
    sku: Sku,
    usual: PurchaseHistoryItem,
    language: Language,
    policy: RulesPolicy,
) -> Clarification:
    """Ask whether an unusually large quantity is right: "50 peti" or the usual "5 peti"."""
    unit, asked = line.unit, line.qty_in_unit
    per_unit = sku.pieces_per(unit) if unit is not None else None
    if unit is None or asked is None or per_unit is None:
        raise ValueError("anomaly_question needs a line with a resolved quantity")
    typical = _whole_units_near(usual.median_qty_pieces, per_unit)
    qtys: list[Decimal | int] = [asked] if typical == asked else [asked, typical]
    return Clarification(
        line_no=line.line_no,
        kind="quantity",
        heard_text=line.draft.raw_text,
        options=_qty_options(qtys, unit, per_unit, language, policy),
        option_values=[format_qty(q) for q in qtys],
    )


def reading_question(line: OrderLine, language: Language, policy: RulesPolicy) -> Clarification:
    """Ask the buyer to confirm a line whose voice or photo readings disagree."""
    labels: list[str] = []
    values: list[str] = []
    if line.qty_pieces is not None and line.unit is not None and line.qty_in_unit is not None:
        labels.append(
            qty_with_pieces_label(
                line.qty_in_unit,
                line.unit,
                line.qty_pieces,
                language,
                policy.button_label_max_chars,
            )
        )
        values.append(f"{line.line_no}|{format_qty(line.qty_in_unit)}|{line.unit.value}")
    return Clarification(
        line_no=line.line_no,
        kind="asr",
        heard_text=line.draft.raw_text,
        options=labels,
        option_values=values,
    )


def order_reading_question(
    order: Order, readings: Mapping[str, str], policy: RulesPolicy
) -> Clarification:
    """Ask the buyer which reading of a whole message is right.

    Each distinct reading in ``readings`` (whitespace and case ignored, first key kept, at most
    ``policy.max_clarification_options``) becomes an option valued ``"reading:<key>"`` with a
    short label from :func:`reading_labels`. With fewer than two distinct readings the question
    has no options, and the buyer has to send the order again.
    """
    keys: list[str] = []
    texts: list[str] = []
    for key, text in readings.items():
        cleaned = " ".join(text.split())
        if cleaned and cleaned.casefold() not in {t.casefold() for t in texts}:
            keys.append(key)
            texts.append(cleaned)
    keep = policy.max_clarification_options
    keys, texts = keys[:keep], texts[:keep]
    if len(keys) < 2:
        return Clarification(line_no=None, kind="asr", heard_text=_heard(order))
    return Clarification(
        line_no=None,
        kind="asr",
        heard_text=_heard(order),
        options=reading_labels(texts, policy.button_label_max_chars),
        option_values=[READING_VALUE_PREFIX + key for key in keys],
    )


def duplicate_question(order: Order, policy: RulesPolicy) -> Clarification:
    """Ask whether a repeated or forwarded order is a new order."""
    new, same = _DUPLICATE_OPTIONS[order.language]
    max_chars = policy.button_label_max_chars
    return Clarification(
        line_no=None,
        kind="duplicate",
        heard_text=_heard(order),
        options=[fit_label(new, max_chars), fit_label(same, max_chars)],
        option_values=["new", "duplicate"],
    )


def _heard(order: Order) -> str:
    return "; ".join(line.draft.raw_text for line in order.lines)


def _whole_units_near(pieces: int, per_unit: int) -> int:
    """The whole number of units nearest to ``pieces`` (halves round up), at least 1."""
    return max(1, (2 * pieces + per_unit) // (2 * per_unit))


def _qty_options(
    qtys: Sequence[Decimal | int],
    unit: UnitKind | None,
    per_unit: int | None,
    language: Language,
    policy: RulesPolicy,
) -> list[str]:
    if unit is None or per_unit is None:
        return []
    max_chars = policy.button_label_max_chars
    labels = [qty_with_pieces_label(q, unit, int(q * per_unit), language, max_chars) for q in qtys]
    return unique_labels(labels, max_chars)
