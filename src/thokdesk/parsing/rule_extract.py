"""Deterministic baseline extractor: intent plus one ``OrderLineDraft`` per requested item.

Steps:

1. ``detect_intent`` and ``detect_language`` on the whole message.
2. For order-like intents, drop framing lines ("Agarwal ji ka order -", a PO's address; see
   ``framing``), ``split_order_lines``, and skip purchase-order noise (headers, totals,
   "key: value" metadata) in multi-line documents.
3. Each segment is scanned and classified:

   * quantity or product words -> one or more items (``items.build_items``);
   * only descriptors ("5 wala", "1 kg wala") -> added to the previous line's product text;
   * an exclusion ("Bikaner wala nahi") or "wala" continuation ("naya MRP wala hi") -> kept in
     the previous line's ``raw_text`` and noted;
   * only an asked price ("116 lagao") -> attached to the previous (or next) line, or to an
     empty-product line if the message has no items at all;
   * only a quantity ("naya shampoo, 1 darjan") or only a product ("1 darjan, naya shampoo")
     -> completes the previous line if that line lacks exactly this part;
   * anything else (fillers, "130 bahut zyada hai") -> kept in the previous ``raw_text``.

Numbers are never guessed: a range, a conflict or two different quantities leave ``quantity``
empty and say why in ``ExtractionResult.notes``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from thokdesk.domain.enums import Intent
from thokdesk.domain.orders import ExtractionResult, OrderLineDraft
from thokdesk.parsing.codes import find_item_codes
from thokdesk.parsing.framing import drop_framing_lines
from thokdesk.parsing.intent import REPEAT_PHRASES, detect_intent, key_line
from thokdesk.parsing.items import LineItem, build_items, quantity_mentions
from thokdesk.parsing.language import detect_language
from thokdesk.parsing.lines import is_document_noise, looks_like_document, split_order_lines
from thokdesk.parsing.mentions import MentionKind, Scan, scan
from thokdesk.parsing.numbers import rupees_to_paise
from thokdesk.parsing.roles import Role, has_product, token_roles
from thokdesk.parsing.vocab import NEGATION_WORDS, WALA_WORDS

LINE_INTENTS = frozenset(
    {Intent.ORDER, Intent.PRICE_ASK, Intent.CHANGE, Intent.ENQUIRY, Intent.CANCEL}
)
REPEAT_NOTE = "repeat_last_order"
_DESCRIPTOR_KINDS = frozenset({MentionKind.PRICE_POINT, MentionKind.WALA, MentionKind.MEASURE})


@dataclass(slots=True)
class _Line:
    raw_parts: list[str]
    item: LineItem
    code: str | None = None
    notes: list[str] = field(default_factory=list)

    def draft(self) -> OrderLineDraft:
        item = self.item
        return OrderLineDraft(
            raw_text=", ".join(part for part in self.raw_parts if part),
            product_text=item.product_text,
            quantity=item.quantity,
            unit=item.unit,
            quantity_text=item.quantity_text,
            price_point_paise=item.price_point_paise,
            buyer_item_code=self.code,
            asked_unit_price_paise=item.asked_unit_price_paise,
            source="rules",
        )


@dataclass(slots=True)
class _Reader:
    lines: list[_Line] = field(default_factory=list)
    pending_ask: int | None = None
    pending_raw: list[str] = field(default_factory=list)

    def read(self, segment: str) -> None:
        cells = segment.replace("|", " ")
        parsed = scan(cells)
        roles = token_roles(parsed)
        codes = find_item_codes(cells)
        has_count = bool(quantity_mentions(parsed.mentions, roles))
        products = has_product(roles) or bool(codes)
        asks = [m for m in parsed.mentions if m.kind is MentionKind.ASK]
        if asks:
            self._ask(
                rupees_to_paise(asks[0].value), segment if not (has_count or products) else None
            )
        if not has_count and not products:
            self._attach(segment, parsed)
            return
        if not has_count and not codes and self.lines and self._qualifies_previous(parsed, roles):
            self.lines[-1].raw_parts.append(segment)
            self.lines[-1].notes.append(f"qualifier: '{segment}'")
            return
        items = build_items(parsed)
        if not codes and self._completes_previous(segment, items, has_count=has_count):
            return
        for index, item in enumerate(items):
            line = _Line(
                [*self.pending_raw, segment], item, codes[0] if codes and not index else None
            )
            self.pending_raw = []
            if self.pending_ask is not None and item.asked_unit_price_paise is None:
                item.asked_unit_price_paise, self.pending_ask = self.pending_ask, None
            self.lines.append(line)

    def _ask(self, paise: int | None, ask_only_segment: str | None) -> None:
        if ask_only_segment is None or paise is None:
            return
        previous = self.lines[-1] if self.lines else None
        if previous is not None and previous.item.asked_unit_price_paise is None:
            previous.item.asked_unit_price_paise = paise
        elif previous is None:
            self.pending_ask = paise

    def _attach(self, segment: str, parsed: Scan) -> None:
        descriptors = [m for m in parsed.mentions if m.kind in _DESCRIPTOR_KINDS]
        if not self.lines:
            if descriptors:
                self.lines.extend(_Line([segment], item) for item in build_items(parsed))
            else:
                self.pending_raw.append(segment)
            return
        previous = self.lines[-1]
        previous.raw_parts.append(segment)
        if not descriptors:
            return
        extra = " ".join(m.text for m in descriptors)
        previous.item.product_text = f"{previous.item.product_text} {extra}".strip()
        points = {m.price_point_paise for m in descriptors if m.price_point_paise is not None}
        if previous.item.price_point_paise is None and len(points) == 1:
            previous.item.price_point_paise = points.pop()

    def _completes_previous(self, segment: str, items: list[LineItem], *, has_count: bool) -> bool:
        """Fill the previous line's missing quantity, or its missing product, from ``segment``."""
        if len(items) != 1 or not self.lines or self.lines[-1].code is not None:
            return False
        previous, item = self.lines[-1].item, items[0]
        quantity_only = has_count and not item.product_text
        product_only = not has_count and item.quantity is None and item.unit is None
        if quantity_only and previous.product_text:
            if previous.quantity is not None or previous.unit is not None or previous.notes:
                return False
            previous.quantity, previous.unit = item.quantity, item.unit
            previous.quantity_text = item.quantity_text
            previous.notes.extend(item.notes)
        elif product_only and not previous.product_text and previous.quantity_text:
            previous.product_text = item.product_text
        else:
            return False
        if previous.price_point_paise is None:
            previous.price_point_paise = item.price_point_paise
        if previous.asked_unit_price_paise is None:
            previous.asked_unit_price_paise = item.asked_unit_price_paise
        self.lines[-1].raw_parts.append(segment)
        return True

    @staticmethod
    def _qualifies_previous(parsed: Scan, roles: list[Role]) -> bool:
        """Exclusions ("Bikaner wala nahi") and wala continuations ("naya MRP wala hi")."""
        keys = {token.key for token in parsed.tokens if token.is_word}
        return bool(keys & NEGATION_WORDS) or (
            bool(keys & WALA_WORDS) and not any(role is Role.UNIT for role in roles)
        )

    def finish(self) -> list[_Line]:
        if self.pending_ask is not None:
            item = LineItem(product_text="", asked_unit_price_paise=self.pending_ask)
            self.lines.append(_Line(self.pending_raw, item))
        return self.lines


def _segments(text: str) -> list[str]:
    lines = [line for line in text.splitlines() if line.strip()]
    document = looks_like_document(text)
    if document:
        lines = [line for line in lines if not is_document_noise(line)]
    segments = [part for line in drop_framing_lines(lines) for part in split_order_lines(line)]
    return [s for s in segments if not is_document_noise(s)] if document else segments


def _says_something(line: _Line) -> bool:
    item = line.item
    numbers = (item.quantity, item.unit, item.price_point_paise, item.asked_unit_price_paise)
    return line.code is not None or any(value is not None for value in numbers)


def _extract_lines(text: str, *, repeat: bool) -> tuple[list[OrderLineDraft], list[str]]:
    reader = _Reader()
    for segment in _segments(text):
        reader.read(segment)
    lines = reader.finish()
    if repeat:  # "same as last time": words without a number are not new items
        lines = [line for line in lines if _says_something(line)]
    drafts: list[OrderLineDraft] = []
    notes: list[str] = []
    for number, line in enumerate(lines, start=1):
        drafts.append(line.draft())
        notes.extend(f"line {number}: {note}" for note in [*line.item.notes, *line.notes])
    return drafts, notes


def _is_repeat(text: str) -> bool:
    line = key_line(scan(text))
    return any(phrase in line for phrase in REPEAT_PHRASES)


def rule_extract(text: str) -> ExtractionResult:
    """Deterministic extraction: intent, language and one draft per item (``source="rules"``).

    Lines are produced for ORDER, PRICE_ASK, CHANGE, ENQUIRY and CANCEL messages. A repeat
    order ("wahi pichhli baar wala bhej do") is ORDER with no lines and the note
    ``"repeat_last_order"``.
    """
    intent = detect_intent(text)
    language = detect_language(text)
    repeat = intent in (Intent.ORDER, Intent.CHANGE) and _is_repeat(text)
    lines: list[OrderLineDraft] = []
    notes: list[str] = []
    if intent in LINE_INTENTS:
        lines, notes = _extract_lines(text, repeat=repeat)
    if repeat:
        notes.append(REPEAT_NOTE)
    return ExtractionResult(intent=intent, lines=lines, language=language, notes=notes)
