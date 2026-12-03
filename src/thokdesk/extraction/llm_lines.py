"""Check an LLM's proposed spans and turn them into ``OrderLineDraft``s with parsed numbers.

Nothing the model returns is trusted as is:

* the intent must be one of the ``Intent`` values;
* every span must occur in the message (after normalisation); spans that do not are dropped;
* quantities, units, price points and asked prices are re-read from the spans by
  ``thokdesk.parsing``. The model never supplies a number directly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from thokdesk.domain.enums import Intent, UnitKind
from thokdesk.domain.orders import OrderLineDraft
from thokdesk.extraction.prompts import MAX_LINES
from thokdesk.parsing import normalize, parse_price_paise, parse_quantities, resolve_quantity

_MAX_SPAN = 200
_WORD_RE = re.compile("[a-z0-9]+|[ऀ-ॣ०-ॿ]+")
_INTENTS = {intent.value: intent for intent in Intent}


@dataclass(slots=True)
class LlmReading:
    """What survived validation of one LLM response."""

    intent: Intent | None = None
    lines: list[OrderLineDraft] = field(default_factory=list)
    flagged: bool = False  # the model reported instruction-like content
    notes: list[str] = field(default_factory=list)


def _words(text: str) -> set[str]:
    return set(_WORD_RE.findall(normalize(text)))


class _Grounding:
    """Checks that a span really comes from the message."""

    def __init__(self, message: str) -> None:
        self.message = message
        self.normalized = normalize(message)
        self.words = _words(message)

    def contains(self, span: str) -> bool:
        normalized = normalize(span)
        if not normalized:
            return False
        if normalized in self.normalized:
            return True
        words = _words(span)
        return bool(words) and words <= self.words

    def as_written(self, span: str) -> str | None:
        """``span`` as it appears in the original message (case kept), if it does."""
        found = self.message.casefold().find(span.casefold())
        return self.message[found : found + len(span)] if found >= 0 else None


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value[:_MAX_SPAN] if value else None


def _single_unit(quantity_text: str) -> UnitKind | None:
    units = {m.unit for m in parse_quantities(quantity_text) if m.unit is not None}
    return units.pop() if len(units) == 1 else None


def _price_point(product_text: str) -> int | None:
    points = {m.price_point_paise for m in parse_quantities(product_text) if m.price_point_paise}
    return points.pop() if len(points) == 1 else None


def _line(
    raw: dict[str, Any], grounding: _Grounding, number: int, notes: list[str]
) -> OrderLineDraft | None:
    product = _text(raw.get("product_text")) or ""
    if product and not grounding.contains(product):
        notes.append(f"llm line {number}: product span not in message, dropped")
        return None
    quantity_text = _text(raw.get("quantity_text"))
    if quantity_text and not grounding.contains(quantity_text):
        notes.append(f"llm line {number}: quantity span not in message, ignored")
        quantity_text = None
    code = _text(raw.get("buyer_item_code"))
    code = grounding.as_written(code) if code else None
    price_text = _text(raw.get("asked_unit_price_text"))
    asked = parse_price_paise(price_text) if price_text and grounding.contains(price_text) else None
    if not (product or quantity_text or code or asked):
        return None
    mention = resolve_quantity(quantity_text) if quantity_text else None
    return OrderLineDraft(
        raw_text=" ".join(part for part in (product, quantity_text) if part),
        product_text=product,
        quantity=mention.value if mention else None,
        unit=mention.unit if mention else (_single_unit(quantity_text) if quantity_text else None),
        quantity_text=quantity_text,
        price_point_paise=_price_point(product) if product else None,
        buyer_item_code=code,
        asked_unit_price_paise=asked,
        source="llm",
    )


def read_llm_output(payload: Any, message: str) -> LlmReading:
    """Validate an LLM response against ``message`` (see module docstring)."""
    reading = LlmReading()
    if not isinstance(payload, dict):
        reading.notes.append("llm output was not a JSON object; ignored")
        return reading
    intent = payload.get("intent")
    reading.intent = _INTENTS.get(intent) if isinstance(intent, str) else None
    if reading.intent is None:
        reading.notes.append("llm intent missing or invalid; ignored")
    reading.flagged = payload.get("instruction_like_content") is True
    raw_lines = payload.get("lines")
    if not isinstance(raw_lines, list):
        reading.notes.append("llm lines missing; ignored")
        return reading
    if len(raw_lines) > MAX_LINES:
        reading.notes.append(f"llm returned {len(raw_lines)} lines; kept the first {MAX_LINES}")
    grounding = _Grounding(message)
    for number, raw in enumerate(raw_lines[:MAX_LINES], start=1):
        if not isinstance(raw, dict):
            reading.notes.append(f"llm line {number}: not an object, dropped")
            continue
        line = _line(raw, grounding, number, reading.notes)
        if line is not None:
            reading.lines.append(line)
    return reading
