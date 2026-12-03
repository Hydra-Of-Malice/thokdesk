"""Merge rule lines with LLM lines, and pick the intent.

Alignment: each LLM line is paired with the unused rule line whose text shares the most words
with it (or the same buyer item code). Paired lines become one ``source="merged"`` draft:

* ``product_text`` comes from the LLM span (better segmentation), else from the rules;
* numbers come from the deterministic parser on both sides. When both sides read a number and
  they differ, the field is left empty and a note explains why, so the order desk asks;
* when only the LLM span yields a quantity, it is used only if the rule parser saw no number
  in that line at all, and the span is not another line's quantity ("Lux 10 wala, aur 20
  wala bhi 2 darjan": "2 darjan" is not copied to the first line); a range or a conflict the
  rules refused to resolve stays unresolved.

Unpaired rule lines are kept (``source="rules"``); unpaired LLM lines are added
(``source="llm"``).
"""

from __future__ import annotations

import re

from thokdesk.domain.enums import Intent
from thokdesk.domain.orders import OrderLineDraft
from thokdesk.parsing import normalize, parse_quantities

_PAIR_THRESHOLD = 0.5
_WORD_RE = re.compile(r"[a-z]+|[ऀ-ॣ०-ॿ]+")
LINE_INTENTS = frozenset(
    {Intent.ORDER, Intent.PRICE_ASK, Intent.CHANGE, Intent.ENQUIRY, Intent.CANCEL}
)
# Rule intents read from explicit cue words; an LLM may not override them.
_STICKY_RULE_INTENTS = frozenset({Intent.CANCEL, Intent.PAYMENT_CLAIM, Intent.PRICE_ASK})


def _words(text: str) -> set[str]:
    return set(_WORD_RE.findall(normalize(text)))


def _pair_score(llm_line: OrderLineDraft, rule_line: OrderLineDraft) -> float:
    if llm_line.buyer_item_code and llm_line.buyer_item_code == rule_line.buyer_item_code:
        return 1.0
    words = _words(llm_line.product_text)
    if not words:
        return 0.0
    return len(words & _words(rule_line.raw_text)) / len(words)


def _rules_saw_numbers(rule_line: OrderLineDraft) -> bool:
    """True if the rule parser found a quantity-like number in the line (and declined it)."""
    return any(m.price_point_paise is None for m in parse_quantities(rule_line.raw_text))


def _agree_price(rule: int | None, llm: int | None, notes: list[str]) -> int | None:
    if rule is not None and llm is not None and rule != llm:
        notes.append(f"asked price differs (rules {rule}, llm {llm} paise); left empty")
        return None
    return rule if rule is not None else llm


def _merge_pair(
    rule: OrderLineDraft,
    llm: OrderLineDraft,
    number: int,
    notes: list[str],
    claimed: set[str],
) -> OrderLineDraft:
    """One merged draft; ``claimed`` holds the quantity spans the rule lines already use."""
    line_notes: list[str] = []
    quantity, unit, quantity_text = rule.quantity, rule.unit, rule.quantity_text
    if rule.quantity is not None and llm.quantity is not None:
        if rule.quantity != llm.quantity or (llm.unit is not None and llm.unit != rule.unit):
            line_notes.append(
                f"quantity differs (rules {rule.quantity_text!r}, llm {llm.quantity_text!r}); "
                "left empty"
            )
            quantity = None
            unit = rule.unit if rule.unit == llm.unit else None
    elif rule.quantity is None and llm.quantity is not None and not _rules_saw_numbers(rule):
        if normalize(llm.quantity_text or "") in claimed:
            line_notes.append(f"llm reused {llm.quantity_text!r} from another line; left empty")
        else:
            quantity, unit, quantity_text = llm.quantity, llm.unit, llm.quantity_text
    elif quantity is None and unit is None:
        unit = llm.unit
    asked = _agree_price(rule.asked_unit_price_paise, llm.asked_unit_price_paise, line_notes)
    notes.extend(f"line {number}: {note}" for note in line_notes)
    return OrderLineDraft(
        raw_text=rule.raw_text,
        product_text=llm.product_text or rule.product_text,
        quantity=quantity,
        unit=unit,
        quantity_text=quantity_text,
        price_point_paise=rule.price_point_paise or llm.price_point_paise,
        buyer_item_code=rule.buyer_item_code or llm.buyer_item_code,
        asked_unit_price_paise=asked,
        source="merged",
    )


def merge_lines(
    rule_lines: list[OrderLineDraft], llm_lines: list[OrderLineDraft]
) -> tuple[list[OrderLineDraft], list[str]]:
    """Merged drafts in message order (rule order, LLM-only lines last) plus notes."""
    notes: list[str] = []
    if not llm_lines:
        return list(rule_lines), notes
    pairs: dict[int, OrderLineDraft] = {}
    extra: list[OrderLineDraft] = []
    for llm_line in llm_lines:
        scores = [
            (_pair_score(llm_line, rule_line), index)
            for index, rule_line in enumerate(rule_lines)
            if index not in pairs
        ]
        best = max(scores, default=(0.0, -1))
        if best[0] >= _PAIR_THRESHOLD:
            pairs[best[1]] = llm_line
        else:
            extra.append(llm_line)
    claimed = {normalize(line.quantity_text) for line in rule_lines if line.quantity_text}
    merged = [
        _merge_pair(rule_line, pairs[index], index + 1, notes, claimed)
        if index in pairs
        else rule_line
        for index, rule_line in enumerate(rule_lines)
    ]
    if extra:
        notes.append(f"{len(extra)} line(s) found only by the llm")
    return merged + extra, notes


def choose_intent(
    rule_intent: Intent, llm_intent: Intent | None, *, distrust_llm: bool, rule_has_items: bool
) -> Intent:
    """The LLM's intent, unless the message looks manipulated, the rules saw explicit cue
    words (cancel, payment claim, price ask), or the rules found items the LLM's intent
    would throw away."""
    if llm_intent is None or distrust_llm or rule_intent in _STICKY_RULE_INTENTS:
        return rule_intent
    if rule_has_items and llm_intent not in LINE_INTENTS:
        return rule_intent
    return llm_intent
