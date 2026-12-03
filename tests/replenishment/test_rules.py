"""Hard rules on single-SKU plans: push detection, price events, data quality, invoices."""

from __future__ import annotations

from datetime import date

import pytest

from tests.replenishment.factories import (
    BISCUIT,
    DETERGENT,
    NOODLES,
    demo_asks,
    demo_demand,
    demo_policy,
    demo_positions,
    demo_terms,
    demo_trigger_order,
    demo_world,
    make_terms,
    plan_for,
    series,
)
from thokdesk.replenishment import (
    CompanyAsk,
    FindingAction,
    InvoiceLine,
    PriceEvent,
    PriceEventKind,
    ReplenishmentPolicy,
    ReplenishmentReason,
    check_inbound_invoice,
    draft_purchase_order,
)
from thokdesk.replenishment.rules import (
    case_exceeds_cap,
    company_ask,
    low_history,
    never_auto_send,
    prebuy_blocked,
    price_drop_pause,
)

R = ReplenishmentReason
POLICY = ReplenishmentPolicy()
# 24 pieces a day, no variation: S = 24 x 5 days = 120 -> 5 cases of 24 from zero stock
STEADY = series("STEADY", [24] * 56)
STEADY_TERMS = make_terms("STEADY", 24, 10_000)


def _ask(cases: int, *, target: bool = False) -> CompanyAsk:
    return CompanyAsk(sku_id="STEADY", cases=cases, mentions_target=target)


def test_steady_plan_needs_five_cases() -> None:
    plan = plan_for(STEADY_TERMS, STEADY)
    assert plan.math.order_up_to_pieces == 120
    assert plan.final_cases == 5


def test_push_detected_far_above_need() -> None:
    plan = plan_for(STEADY_TERMS, STEADY)
    found = company_ask(plan, _ask(7), allowed_cases=5, policy=POLICY)
    assert found is not None
    assert found.code is R.PUSH_DETECTED
    assert found.action is FindingAction.HOLD_EXCESS
    assert found.facts["held_cases"] == 2
    assert found.facts["extra_cover_days"] == pytest.approx(2.0)  # 48 pieces / 24 a day
    assert found.facts["excess_pct"] == pytest.approx(40.0)  # above the 30% threshold


def test_small_excess_is_held_but_not_called_a_push() -> None:
    plan = plan_for(STEADY_TERMS, STEADY)
    found = company_ask(plan, _ask(6), allowed_cases=5, policy=POLICY)
    assert found is not None
    assert found.code is R.COMPANY_ASK_ABOVE_NEED  # 20% and 1 day of cover


def test_target_language_is_always_a_push() -> None:
    plan = plan_for(STEADY_TERMS, STEADY)
    found = company_ask(plan, _ask(6, target=True), allowed_cases=5, policy=POLICY)
    assert found is not None and found.code is R.PUSH_DETECTED
    assert "target" in found.reason_en


def test_extra_cover_days_threshold_flags_a_push() -> None:
    # 1 case of 240 on top of 9 justified cases: 11% above need, but 10 days of cover
    terms = make_terms("STEADY", 240, 10_000)
    plan = plan_for(terms, STEADY, policy=POLICY)
    found = company_ask(plan, _ask(10), allowed_cases=9, policy=POLICY)
    assert found is not None and found.code is R.PUSH_DETECTED


def test_ask_within_need_is_not_held() -> None:
    plan = plan_for(STEADY_TERMS, STEADY)
    assert company_ask(plan, _ask(5), allowed_cases=5, policy=POLICY) is None


def test_ask_without_sales_is_a_push() -> None:
    plan = plan_for(STEADY_TERMS, series("STEADY", [0] * 56))
    found = company_ask(plan, _ask(2), allowed_cases=0, policy=POLICY)
    assert found is not None and found.code is R.PUSH_DETECTED
    assert "no recent sales" in found.reason_en


def test_low_history_asks_instead_of_guessing() -> None:
    plan = plan_for(STEADY_TERMS, series("STEADY", [24] * 10))
    found = low_history(plan, POLICY)
    assert found is not None
    assert found.action is FindingAction.HOLD_LINE
    assert found.facts["history_days"] == 10
    assert found.question_en is not None and "How many cases" in found.question_en


def test_low_history_is_silent_when_nothing_is_needed() -> None:
    plan = plan_for(STEADY_TERMS, series("STEADY", [24] * 10), available=500)
    assert low_history(plan, POLICY) is None


def test_case_exceeds_cap_asks() -> None:
    terms = make_terms("STEADY", 1_000, 10_000)  # one case is 41 days of cover
    found = case_exceeds_cap(plan_for(terms, STEADY))
    assert found is not None and found.code is R.CASE_EXCEEDS_CAP
    assert found.facts["cover_days_with_min"] == pytest.approx(1000 / 24, abs=1e-3)
    assert found.question_en == "Order 1 case(s) of Item STEADY anyway?"


def test_price_cut_pauses_buying() -> None:
    cut = PriceEvent(
        kind=PriceEventKind.CUT, effective_on=date(2026, 12, 25), change_bp=500, sku_ids=("STEADY",)
    )
    plan = plan_for(STEADY_TERMS, STEADY, policy=ReplenishmentPolicy(price_events=(cut,)))
    found = price_drop_pause(plan)
    assert found is not None
    assert found.action is FindingAction.HOLD_LINE
    assert "25 Dec 2026" in found.reason_en


def test_price_event_outside_window_is_ignored() -> None:
    far = PriceEvent(
        kind=PriceEventKind.CUT, effective_on=date(2027, 3, 1), change_bp=500, sku_ids=("STEADY",)
    )
    plan = plan_for(STEADY_TERMS, STEADY, policy=ReplenishmentPolicy(price_events=(far,)))
    assert price_drop_pause(plan) is None


def test_prebuy_blocked_for_expiry_prone() -> None:
    hike = PriceEvent(
        kind=PriceEventKind.HIKE,
        effective_on=date(2026, 12, 22),
        change_bp=800,
        sku_ids=("STEADY",),
    )
    policy = ReplenishmentPolicy(price_events=(hike,))
    terms = make_terms("STEADY", 24, 10_000, shelf=90)
    plan = plan_for(terms, STEADY, policy=policy)
    assert not plan.prebuy_allowed
    assert plan.final_cases == plan.core_cases
    found = prebuy_blocked(plan, policy)
    assert found is not None and found.code is R.PREBUY_BLOCKED
    assert found.facts["prebuy_cases"] == plan.prebuy_cases > 0


def test_prebuy_allowed_for_long_shelf_life() -> None:
    hike = PriceEvent(
        kind=PriceEventKind.HIKE,
        effective_on=date(2026, 12, 22),
        change_bp=800,
        sku_ids=("STEADY",),
    )
    plan = plan_for(STEADY_TERMS, STEADY, policy=ReplenishmentPolicy(price_events=(hike,)))
    # 5 extra days x 24 = 120 more pieces -> 10 cases instead of 5
    assert plan.prebuy_allowed
    assert plan.final_cases == 10


def test_never_auto_send_finding() -> None:
    found = never_auto_send()
    assert found.code is R.NEVER_AUTO_SEND
    assert "approves" in found.reason_en


# --------------------------------------------------------------------------- R9 invoice hook


def _approved_demo_po():
    po = draft_purchase_order(
        demo_world(),
        demo_demand(),
        demo_terms(),
        demo_policy(),
        trigger_order=demo_trigger_order(),
        positions=demo_positions(),
        company_asks=demo_asks(),
    )
    return po.approve("warehouse manager")


def test_invoice_matching_po_has_no_findings() -> None:
    po = _approved_demo_po()
    lines = [
        InvoiceLine(
            sku_id=line.sku_id,
            description=line.sku_name,
            cases=line.cases,
            price_per_case_paise=line.price_per_case_paise,
        )
        for line in po.lines
    ]
    assert check_inbound_invoice(po, lines, demo_terms()) == []


def test_invoice_mismatches_hold_stock_acceptance() -> None:
    po = _approved_demo_po()
    by_sku = {line.sku_id: line for line in po.lines}
    lines = [
        InvoiceLine(
            sku_id=line.sku_id,
            description=line.sku_name,
            cases=line.cases,
            price_per_case_paise=line.price_per_case_paise,
        )
        for line in po.lines
        if line.sku_id not in (NOODLES, DETERGENT, BISCUIT)
    ]
    noodles, detergent, biscuit = by_sku[NOODLES], by_sku[DETERGENT], by_sku[BISCUIT]
    lines += [
        InvoiceLine(
            sku_id=NOODLES,
            description="noodles",
            cases=noodles.cases - 2,
            price_per_case_paise=noodles.price_per_case_paise,
        ),
        InvoiceLine(
            sku_id=DETERGENT,
            description="detergent",
            cases=detergent.cases,
            price_per_case_paise=detergent.price_per_case_paise + 6_000,
        ),
        InvoiceLine(
            sku_id=BISCUIT,
            description="biscuit",
            cases=biscuit.cases,
            price_per_case_paise=biscuit.price_per_case_paise,
            batch="B123",
            shelf_life_left_days=30,
        ),
        InvoiceLine(sku_id=None, description="free gift sachet", cases=1, price_per_case_paise=0),
    ]
    findings = check_inbound_invoice(po, lines, demo_terms())
    codes = {f.code for f in findings}
    assert codes == {
        R.INVOICE_SHORT_SUPPLY,
        R.INVOICE_RATE_ABOVE_PO,
        R.INVOICE_SHORT_SHELF_LIFE,
        R.INVOICE_NOT_ON_PO,
    }
    assert all(f.action is FindingAction.HOLD_LINE and f.question_en for f in findings)
    shelf = next(f for f in findings if f.code is R.INVOICE_SHORT_SHELF_LIFE)
    assert shelf.facts["shelf_life_left_pct"] == pytest.approx(25.0)  # 30 of 120 days


def test_invoice_against_unapproved_po_and_over_supply() -> None:
    po = draft_purchase_order(demo_world(), demo_demand(), demo_terms(), demo_policy())
    lines = [
        InvoiceLine(
            sku_id=line.sku_id,
            description=line.sku_name,
            cases=line.cases + 1,
            price_per_case_paise=line.price_per_case_paise,
        )
        for line in po.lines
    ]
    codes = [f.code for f in check_inbound_invoice(po, lines, demo_terms())]
    assert codes[0] is R.INVOICE_PO_NOT_APPROVED
    assert codes.count(R.INVOICE_OVER_SUPPLY) == len(po.lines)
