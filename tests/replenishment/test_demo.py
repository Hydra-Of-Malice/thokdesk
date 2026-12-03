"""End-to-end draft over the 5-SKU synthetic demo (research notes, section 5 scenarios).

One draft shows: low stock after a part-fill, a festival bump, a price-hike pre-buy, a cash cap
that defers the C-class line, and a near-expiry SKU whose company push is held.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

import pytest

from tests.replenishment.factories import (
    BISCUIT,
    CHOCOLATE,
    DETERGENT,
    DISHBAR,
    NOODLES,
    demo_asks,
    demo_demand,
    demo_policy,
    demo_positions,
    demo_terms,
    demo_trigger_order,
    demo_world,
)
from thokdesk.replenishment import (
    AbcClass,
    DraftPurchaseOrder,
    POStatus,
    ReplenishmentReason,
    RuleFinding,
    draft_purchase_order,
)
from thokdesk.replenishment.explain import fmt_qty

R = ReplenishmentReason
BUDGET = 2_310_000  # ₹23,100: enough for every A and B line, not for the C line
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _draft(budget: int | None = BUDGET) -> DraftPurchaseOrder:
    return draft_purchase_order(
        demo_world(),
        demo_demand(),
        demo_terms(),
        demo_policy(budget_paise=budget),
        trigger_order=demo_trigger_order(),
        positions=demo_positions(),
        company_asks=demo_asks(),
    )


@pytest.fixture(scope="module")
def po() -> DraftPurchaseOrder:
    return _draft()


def _line(po: DraftPurchaseOrder, sku_id: str):
    return next(line for line in po.lines if line.sku_id == sku_id)


def test_draft_waits_for_approval(po: DraftPurchaseOrder) -> None:
    assert po.status is POStatus.AWAITING_APPROVAL
    assert po.auto_send_allowed is False
    assert po.reason_codes[0] is R.NEVER_AUTO_SEND
    assert po.trigger_order_id == "ORD-0042"
    assert "Not sent" in po.summary_en and "मंज़ूरी" in po.summary_hi


def test_abc_classes(po: DraftPurchaseOrder) -> None:
    classes = {line.sku_id: line.abc_class for line in po.lines}
    assert classes == {
        CHOCOLATE: AbcClass.A,
        DETERGENT: AbcClass.A,
        NOODLES: AbcClass.A,
        BISCUIT: AbcClass.B,
    }


def test_part_fill_low_stock(po: DraftPurchaseOrder) -> None:
    line = _line(po, NOODLES)
    assert line.math.on_hand_pieces == 0
    assert line.math.backorder_pieces == 152  # 192 asked, 40 filled
    assert line.math.inventory_position_pieces == -152
    assert line.cases == 7
    assert R.BACKORDER_ADDED in line.reason_codes
    assert "152 pcs short on order ORD-0042" in line.reason_en


def test_festival_bump(po: DraftPurchaseOrder) -> None:
    line = _line(po, CHOCOLATE)
    assert line.forecast.uplift_label == "Christmas-New Year"
    assert line.forecast.uplift_factor == 1.4
    assert line.forecast.adjusted_mean_per_day == pytest.approx(
        1.4 * line.forecast.mean_per_day, abs=1e-3
    )
    assert R.FESTIVAL_UPLIFT in line.reason_codes
    assert "Christmas-New Year" in line.reason_hi


def test_price_hike_prebuy(po: DraftPurchaseOrder) -> None:
    line = _line(po, DETERGENT)
    assert line.math.prebuy_days == 5
    assert line.math.need_cases == 1
    assert line.cases == 3  # 1 case of need + 2 cases bought before the 8% rise
    prebuy = next(f for f in line.findings if f.code is R.PRICE_HIKE_PREBUY)
    assert prebuy.facts["prebuy_cases"] == 2
    assert prebuy.facts["saving_paise"] == 42_240  # 2 x ₹2,640 x 8%


def test_cash_cap_defers_the_c_line(po: DraftPurchaseOrder) -> None:
    assert all(line.sku_id != DISHBAR for line in po.lines)
    held = next(h for h in po.held_lines if h.sku_id == DISHBAR)
    assert held.reason_codes == [R.BUDGET_DEFERRED]
    assert (held.requested_cases, held.allowed_cases) == (1, 0)
    assert po.total_paise <= BUDGET
    assert po.deferred_paise == 54_000
    assert "₹23,100" in po.summary_en


def test_near_expiry_push_is_held(po: DraftPurchaseOrder) -> None:
    line = _line(po, BISCUIT)
    assert line.cases == 2
    assert R.EXPIRY_PRONE in line.reason_codes
    held = next(h for h in po.held_lines if h.sku_id == BISCUIT)
    assert held.requested_by == "company salesman"
    assert (held.requested_cases, held.allowed_cases, held.held_cases) == (20, 2, 18)
    assert held.reason_codes == [R.PUSH_DETECTED, R.EXPIRY_PRONE]
    assert "FEFO" in held.reason_en
    assert "21-day limit" in held.reason_en


def test_without_budget_every_line_is_kept() -> None:
    po = _draft(None)
    assert {line.sku_id for line in po.lines} == {NOODLES, DETERGENT, CHOCOLATE, BISCUIT, DISHBAR}
    assert R.BUDGET_DEFERRED not in po.reason_codes


def test_totals_add_up(po: DraftPurchaseOrder) -> None:
    assert po.total_paise == sum(line.cases * line.price_per_case_paise for line in po.lines)
    assert po.total_cases == sum(line.cases for line in po.lines)


def test_draft_is_deterministic() -> None:
    assert _draft().model_dump() == _draft().model_dump()


def test_json_round_trip(po: DraftPurchaseOrder) -> None:
    assert DraftPurchaseOrder.model_validate_json(po.model_dump_json()) == po


# --------------------------------------------------------------------------- traceability


def _norm(token: str) -> str:
    return fmt_qty(float(token.replace(",", "")))


def _numbers(text: str) -> set[str]:
    return {_norm(t) for t in NUMBER.findall(text)}


def _allowed(pairs: Iterable[tuple[str, Any]]) -> set[str]:
    """Every display form a computed value can take in a sentence."""
    out: set[str] = set()
    for key, value in pairs:
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, int | float):
            out.add(fmt_qty(value))
            if key.endswith("_paise"):
                out.add(fmt_qty(value / 100))
            if key == "relative_spread":
                out.add(fmt_qty(value * 100))
        else:
            out |= _numbers(str(value))
    return out


_TEXT_FIELDS = frozenset(
    {"reason_en", "reason_hi", "basis", "question_en", "question_hi", "summary_en", "summary_hi"}
)


def _flatten(data: dict[str, Any]) -> Iterable[tuple[str, Any]]:
    """Computed fields only: the rendered sentences themselves are never a source of numbers."""
    for key, value in data.items():
        if key in _TEXT_FIELDS:
            continue
        if isinstance(value, dict):
            yield from _flatten(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    yield from _flatten(item)
        else:
            yield key, value


def test_traceability_check_is_not_vacuous(po: DraftPurchaseOrder) -> None:
    line = po.lines[0]
    allowed = _allowed([*_flatten(line.model_dump()), *_facts(line.findings)])
    assert "987654" not in allowed
    assert not _numbers(line.reason_en + " 987654") <= allowed


def _facts(findings: list[RuleFinding]) -> Iterable[tuple[str, Any]]:
    for finding in findings:
        yield from finding.facts.items()


def test_every_number_in_a_line_reason_comes_from_its_fields(po: DraftPurchaseOrder) -> None:
    for line in po.lines:
        allowed = _allowed([*_flatten(line.model_dump()), *_facts(line.findings)])
        for text in (line.reason_en, line.reason_hi, line.confidence.basis):
            assert _numbers(text) <= allowed, (line.sku_id, _numbers(text) - allowed)


def test_every_number_in_a_held_reason_comes_from_its_fields(po: DraftPurchaseOrder) -> None:
    for held in po.held_lines:
        allowed = _allowed([*_flatten(held.model_dump()), *_facts(held.findings)])
        for text in (held.reason_en, held.reason_hi):
            assert _numbers(text) <= allowed, (held.sku_id, _numbers(text) - allowed)


def test_every_number_in_the_summary_comes_from_po_fields(po: DraftPurchaseOrder) -> None:
    short = sum(line.math.backorder_pieces for line in po.lines if line.math)
    pairs = [
        *_flatten(po.model_dump(exclude={"lines", "held_lines", "questions", "findings"})),
        ("lines", len(po.lines)),
        ("held", len(po.held_lines)),
        ("questions", len(po.questions)),
        ("short_pieces", short),
    ]
    allowed = _allowed(pairs)
    for text in (po.summary_en, po.summary_hi):
        assert _numbers(text) <= allowed, _numbers(text) - allowed
