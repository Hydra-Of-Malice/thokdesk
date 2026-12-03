"""Answers to the rules engine's questions, given by tapping an option button.

``rules.decide`` asks about SKUs, units, quantities, disputed readings and possible duplicates
(option values are documented in ``thokdesk.rules.clarify``). The questions are stored with each
``decision`` audit event. A tap on ``clarify.<line_no>.<option>`` (``0`` for order-level
questions) is matched back to its question, applied to the order, and the order is decided
again. An answer that confirms a quantity marks the line ``CUSTOMER_CONFIRMED`` so the history
check does not ask the same question on every re-decide. Picking one reading of a disputed voice
note (``"reading:<key>"``) re-reads the whole order from that transcript: extraction and
matching run again on it, then the rules.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from thokdesk.app.order_ops import dedupe
from thokdesk.app.records import readings_of
from thokdesk.channels.buttons import ButtonAction
from thokdesk.domain.catalogue import Catalogue
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import LineStatus, MatchStatus, OrderStatus, ReasonCode, UnitKind
from thokdesk.domain.messages import GateResult, InboundMessage
from thokdesk.domain.orders import (
    Clarification,
    ExtractionResult,
    MatchResult,
    Order,
    OrderLine,
)

if TYPE_CHECKING:
    from thokdesk.app.pipeline import Pipeline

R = ReasonCode
_ACTION = re.compile(r"clarify\.(\d+)\.(\d+)")
_READING_CODES = frozenset({R.ASR_DISAGREEMENT, R.OCR_LOW_CONFIDENCE})
_DUPLICATE_CODES = frozenset({R.POSSIBLE_DUPLICATE_ORDER, R.FORWARDED_MESSAGE})
# Answers that show the buyer a piece count, so the quantity counts as confirmed.
_CONFIRMING_KINDS = frozenset({"quantity", "unit", "asr"})
READING_PREFIX = "reading:"
"""Whole-message reading options are valued ``"reading:<key>"`` (see ``rules.clarify``)."""


def reading_key(clarification: Clarification, value: str) -> str | None:
    """The reading key of a whole-message reading choice, else ``None``."""
    if clarification.kind != "asr" or not value.startswith(READING_PREFIX):
        return None
    return value.removeprefix(READING_PREFIX) or None


def find_choice(
    action: str, title: str | None, clarifications: list[Clarification]
) -> tuple[Clarification, int] | None:
    """Which option was tapped: by ``clarify.<line_no>.<option>`` first, then by a unique title."""
    match = _ACTION.fullmatch(action)
    if match:
        line_no = int(match.group(1)) or None
        option = int(match.group(2))
        for clarification in clarifications:
            if clarification.line_no == line_no and option < len(clarification.options):
                return clarification, option
    wanted = (title or "").strip()
    if wanted:
        hits = [
            (c, k) for c in clarifications for k, label in enumerate(c.options) if label == wanted
        ]
        if len(hits) == 1:
            return hits[0]
    return None


def option_value(clarification: Clarification, index: int) -> str:
    """The machine value of option ``index`` (its label if the question carries no values)."""
    if index < len(clarification.option_values):
        return clarification.option_values[index]
    return clarification.options[index]


def apply_choice(
    order: Order,
    clarification: Clarification,
    value: str,
    catalogue: Catalogue,
    *,
    readings: Mapping[str, ExtractionResult] | None = None,
) -> Order | None:
    """Apply one answer to ``order``; ``None`` if the value does not fit the question.

    * ``sku``: set ``sku_id`` and mark the match MATCHED.
    * ``unit``: set ``unit`` (a ``UnitKind`` value).
    * ``quantity``: set ``qty_in_unit`` (a quantity in the line's unit).
    * ``asr``: ``"<line_no>|<qty>|<unit>"``; set both and drop the reading code.
    * ``asr`` (order level): ``"reading:<key>"``; replace every line with the lines of
      ``readings[key]`` (the chosen transcript, already extracted), unmatched and numbered from
      1, and drop the order's reading codes. The caller matches the new lines.
    * ``duplicate``: ``"new"`` drops ``POSSIBLE_DUPLICATE_ORDER`` and ``FORWARDED_MESSAGE``.
      (``"duplicate"`` is not applied: the caller cancels the order instead.)
    """
    kind = clarification.kind
    key = reading_key(clarification, value)
    if key is not None:
        chosen = (readings or {}).get(key)
        return reread(order, chosen) if chosen is not None else None
    if kind == "duplicate":
        if value != "new":
            return None
        codes = [c for c in order.reason_codes if c not in _DUPLICATE_CODES]
        return order.model_copy(update={"reason_codes": codes})
    line_no = clarification.line_no
    updates: dict[str, Any]
    if kind == "asr":
        parsed = _reading(value)
        if parsed is None:
            return None
        line_no, qty, unit = parsed
        updates = {"qty_in_unit": qty, "unit": unit}
    elif kind == "sku" and value in {s.sku_id for s in catalogue.skus}:
        updates = {"sku_id": value}
    elif kind == "unit" and (unit := _unit(value)) is not None:
        updates = {"unit": unit}
    elif kind == "quantity" and (qty := _decimal(value)) is not None and qty > 0:
        updates = {"qty_in_unit": qty}
    else:
        return None
    index = next((i for i, line in enumerate(order.lines) if line.line_no == line_no), None)
    if index is None:
        return None
    lines = list(order.lines)
    lines[index] = _answered(lines[index], kind, updates)
    order_codes = order.reason_codes
    if kind == "asr":
        order_codes = [c for c in order_codes if c not in _READING_CODES]
    return order.model_copy(update={"lines": lines, "reason_codes": order_codes})


def resolve_choice(
    p: Pipeline, order: Order, tap: ButtonAction, message: InboundMessage, customer: Customer
) -> list[GateResult]:
    """Handle a tap on a question's option: apply it, decide again and reply.

    "Same as before" on a duplicate question cancels this draft; nothing new is created.
    """
    if order.status is not OrderStatus.NEEDS_CLARIFICATION:
        return p.reason_notice(R.STALE_BUTTON, message, order.language, order)
    stored = p.last_decision(order.order_id)
    questions = [Clarification(**c) for c in stored.get("clarifications", [])]
    choice = find_choice(tap.action, message.text, questions)
    if choice is None:
        p.audit("clarification_unmatched", {"action": tap.action}, order_id=order.order_id)
        return p.notify("use_buttons", message, order.language, order)
    clarification, index = choice
    value = option_value(clarification, index)
    p.audit(
        "clarification_answered",
        {"kind": clarification.kind, "value": value, "line_no": clarification.line_no},
        order_id=order.order_id,
    )
    if clarification.kind == "duplicate" and value == "duplicate":
        cancelled = p.move(order, OrderStatus.CANCELLED, R.POSSIBLE_DUPLICATE_ORDER)
        p.save(cancelled, "duplicate_cancelled", {})
        return p.notify("cancelled", message, order.language, cancelled)
    readings: dict[str, ExtractionResult] = {}
    key = reading_key(clarification, value)
    if key is not None and (text := readings_of(p.store, order.order_id).get(key)):
        readings[key] = p.extract(text, order.language)  # the chosen transcript, read again
    updated = apply_choice(order, clarification, value, p.world.catalogue, readings=readings)
    if updated is None:
        return p.notify("use_buttons", message, order.language, order)
    if key is not None:
        updated = _match_lines(p, updated, customer)
    decision = p.decide(updated, customer)
    p.save_decision(decision)
    return p.reply(decision, customer)


def reread(order: Order, chosen: ExtractionResult) -> Order | None:
    """``order`` re-read from the reading the buyer chose; ``None`` if it names no product.

    Every line is replaced by a fresh, unmatched line per product in ``chosen`` (quantity and
    unit as the deterministic parser read them), and the order's reading codes give way to
    ``chosen``'s own codes. Nothing is marked ``CUSTOMER_CONFIRMED``: the buyer picked a
    reading, not a piece count, so every gate runs again.
    """
    drafts = [d for d in chosen.lines if d.product_text.strip()]
    if not drafts:
        return None
    lines = [
        OrderLine(line_no=n, draft=d, unit=d.unit, qty_in_unit=d.quantity)
        for n, d in enumerate(drafts, start=1)
    ]
    codes = [c for c in [*order.reason_codes, *chosen.reason_codes] if c not in _READING_CODES]
    return order.model_copy(update={"lines": lines, "reason_codes": dedupe(codes)})


def _match_lines(p: Pipeline, order: Order, customer: Customer) -> Order:
    """Match every line of a re-read order against the catalogue, as a new order is."""
    history = p.world.history(customer.customer_id)
    lines = []
    for line in order.lines:
        result = p.matcher.match(line.draft, customer, history)
        lines.append(
            line.model_copy(
                update={
                    "match": result,
                    "sku_id": result.sku_id,
                    "reason_codes": dedupe([*line.reason_codes, *result.reason_codes]),
                }
            )
        )
    return order.model_copy(update={"lines": lines})


def _answered(line: OrderLine, kind: str, updates: dict[str, Any]) -> OrderLine:
    codes = list(line.reason_codes)
    match = line.match
    if kind == "sku":
        base = match or MatchResult(status=MatchStatus.NO_MATCH)
        match = base.model_copy(
            update={
                "status": MatchStatus.MATCHED,
                "sku_id": updates["sku_id"],
                "confidence": 1.0,
                "reason_codes": dedupe([*base.reason_codes, R.CUSTOMER_CONFIRMED]),
            }
        )
        codes = [c for c in codes if c not in (R.AMBIGUOUS_MATCH, R.NO_MATCH)]
    if kind == "asr":
        codes = [c for c in codes if c not in _READING_CODES]
    if kind in _CONFIRMING_KINDS:
        codes.append(R.CUSTOMER_CONFIRMED)
    return line.model_copy(
        update={
            **updates,
            "match": match,
            "status": LineStatus.PENDING,
            "qty_pieces": None,
            "filled_pieces": None,
            "quote": None,
            "reason_codes": dedupe(codes),
        }
    )


def _reading(value: str) -> tuple[int, Decimal, UnitKind] | None:
    parts = value.split("|")
    if len(parts) != 3 or not parts[0].isdigit():
        return None
    qty, unit = _decimal(parts[1]), _unit(parts[2])
    if qty is None or qty <= 0 or unit is None:
        return None
    return int(parts[0]), qty, unit


def _decimal(text: str) -> Decimal | None:
    try:
        value = Decimal(text) if text else None
    except InvalidOperation:
        return None
    return value if value is not None and value.is_finite() else None


def _unit(text: str) -> UnitKind | None:
    try:
        return UnitKind(text) if text else None
    except ValueError:
        return None
