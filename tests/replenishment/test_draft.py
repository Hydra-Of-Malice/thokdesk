"""Single-SKU drafts: each rule as it plays out in a full purchase order."""

from __future__ import annotations

from datetime import date

import pytest

from tests.replenishment.factories import (
    TODAY,
    make_order,
    make_sku,
    make_terms,
    make_world,
    one_sku_draft,
    series,
)
from thokdesk.domain.enums import LineStatus
from thokdesk.replenishment import (
    CompanyAsk,
    ConfidenceLevel,
    DemandHistory,
    DemandSource,
    DemandUplift,
    FindingAction,
    ForecastMethod,
    POStatus,
    PriceEvent,
    PriceEventKind,
    ReplenishmentPolicy,
    ReplenishmentReason,
    StockPosition,
    draft_purchase_order,
)

R = ReplenishmentReason
STEADY = series("STEADY", [10] * 56)  # 10 a day: S = 50 pieces over 5 days


def _codes(po) -> set[ReplenishmentReason]:
    return set(po.reason_codes)


def test_basic_line_and_never_auto_send() -> None:
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, stock=(8, 0))
    assert po.status is POStatus.AWAITING_APPROVAL
    assert po.auto_send_allowed is False and po.requires_human_approval is True
    assert po.findings[0].code is R.NEVER_AUTO_SEND
    (line,) = po.lines
    # need 50 - 8 = 42 pieces -> 4 cases of 12
    assert line.math is not None and line.math.net_need_pieces == 42
    assert line.cases == 4 and line.pieces == 48
    assert line.line_total_paise == po.total_paise == 48_000
    assert line.confidence.level is ConfidenceLevel.HIGH
    assert "Not sent" in po.summary_en


def test_moq_lifts_the_order() -> None:
    po = one_sku_draft(make_terms("STEADY", 12, 12_000, moq=6), STEADY, stock=(8, 0))
    (line,) = po.lines
    assert line.cases == 6
    assert R.MOQ_APPLIED in line.reason_codes
    assert "Company minimum is 6 cases, so 6 instead of 4" in line.reason_en


def test_on_order_stock_reduces_the_need() -> None:
    positions = {"STEADY": StockPosition(sku_id="STEADY", on_order_pieces=30)}
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, stock=(8, 0), positions=positions)
    (line,) = po.lines
    assert line.cases == 1  # 50 - 8 - 30 = 12 pieces
    assert "+ 30 on order" in line.reason_en


def test_reserved_stock_is_not_available() -> None:
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, stock=(50, 50))
    assert po.lines[0].math.on_hand_pieces == 0


def test_nothing_needed_gives_an_empty_draft() -> None:
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, stock=(500, 0))
    assert po.lines == [] and po.held_lines == []
    assert po.status is POStatus.DRAFT


def test_shelf_life_cap_trims_expiry_prone_lines() -> None:
    policy = ReplenishmentPolicy(review_period_days=14)  # H = 16 days: S = 160 pieces
    po = one_sku_draft(make_terms("STEADY", 50, 10_000, shelf=45), STEADY, policy=policy)
    (line,) = po.lines
    assert line.math.cover_cap_days == 13  # floor(45 x 0.3)
    assert line.cases == 2  # 4 wanted, 13 days x 10 = 130 pieces -> 2 cases of 50
    assert R.SHELF_LIFE_CAPPED in line.reason_codes
    assert R.EXPIRY_PRONE in line.reason_codes
    assert line.math.cover_days_after_receipt == pytest.approx(10.0)


def test_max_cover_cap() -> None:
    policy = ReplenishmentPolicy(review_period_days=14, max_cover_days=7)
    po = one_sku_draft(make_terms("STEADY", 50, 10_000), STEADY, policy=policy)
    (line,) = po.lines
    assert line.cases == 1  # 7 days x 10 = 70 pieces -> 1 case of 50
    assert R.MAX_COVER_CAPPED in line.reason_codes


def test_case_larger_than_cap_is_held_with_a_question() -> None:
    po = one_sku_draft(make_terms("STEADY", 500, 10_000), STEADY)
    assert po.lines == []
    (held,) = po.held_lines
    assert held.requested_cases == 1 and held.allowed_cases == 0
    assert R.CASE_EXCEEDS_CAP in held.reason_codes
    assert po.questions[0].code is R.CASE_EXCEEDS_CAP


def test_too_little_history_becomes_a_question() -> None:
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), series("STEADY", [10] * 10))
    assert po.lines == []
    assert po.status is POStatus.DRAFT
    (held,) = po.held_lines
    assert held.reason_codes == [R.LOW_HISTORY]
    (question,) = po.questions
    assert question.sku_id == "STEADY"
    assert "How many cases of Item STEADY" in question.question_en
    assert "कितने केस" in question.question_hi


def test_no_history_without_backorder_is_silent() -> None:
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), None)
    assert po.lines == [] and po.held_lines == [] and po.questions == []


def test_new_sku_gets_a_low_confidence_trial() -> None:
    po = one_sku_draft(make_terms("NEW", 24, 30_000, new=True, moq=2), None)
    (line,) = po.lines
    assert line.cases == 2  # trial of 1 case lifted to the MOQ
    assert line.confidence.level is ConfidenceLevel.LOW
    assert line.reason_codes == [R.NEW_SKU_TRIAL]
    assert line.forecast is None and line.math is None


def test_discontinued_sku_is_never_ordered() -> None:
    sku = make_sku("OLD", "Old Item", "general", 12, active=False)
    po = one_sku_draft(make_terms("OLD", 12, 12_000), series("OLD", [10] * 56), sku=sku)
    assert po.lines == []
    assert po.held_lines[0].reason_codes == [R.DISCONTINUED]


def test_price_cut_holds_the_line_and_asks() -> None:
    cut = PriceEvent(
        kind=PriceEventKind.MRP_CHANGE, effective_on=date(2026, 12, 24), sku_ids=("STEADY",)
    )
    policy = ReplenishmentPolicy(price_events=(cut,))
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, policy=policy)
    assert po.lines == []
    assert po.held_lines[0].reason_codes == [R.PRICE_DROP_PAUSE]
    assert "MRP changes on 24 Dec 2026" in po.held_lines[0].reason_en
    assert po.questions[0].code is R.PRICE_DROP_PAUSE


def test_prebuy_blocked_is_held_separately() -> None:
    hike = PriceEvent(
        kind=PriceEventKind.HIKE,
        effective_on=date(2026, 12, 22),
        change_bp=500,
        sku_ids=("STEADY",),
    )
    policy = ReplenishmentPolicy(price_events=(hike,))
    po = one_sku_draft(make_terms("STEADY", 12, 12_000, shelf=60), STEADY, policy=policy)
    (line,) = po.lines
    assert line.cases == 5  # demand only: 50 pieces
    (held,) = po.held_lines
    assert held.requested_by == "price_hike_prebuy"
    assert R.PREBUY_BLOCKED in held.reason_codes and R.EXPIRY_PRONE in held.reason_codes


def test_push_is_held_and_line_keeps_the_justified_quantity() -> None:
    ask = CompanyAsk(sku_id="STEADY", cases=20, source="scheme circular")
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, company_asks=[ask])
    assert po.lines[0].cases == 5
    (held,) = po.held_lines
    assert (held.requested_cases, held.allowed_cases, held.held_cases) == (20, 5, 15)
    assert held.requested_by == "scheme circular"
    assert held.reason_codes == [R.PUSH_DETECTED]


def test_case_pack_mismatch_is_asked_but_line_kept() -> None:
    sku = make_sku("STEADY", "Item STEADY", "general", 24)
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, sku=sku)
    assert po.lines[0].cases == 5
    assert R.CASE_PACK_MISMATCH in po.lines[0].reason_codes
    assert po.questions[0].code is R.CASE_PACK_MISMATCH


def test_dying_sku_uses_tsb_and_orders_nothing_when_stock_covers() -> None:
    history = series("SLOW", [2, 0, 1, 0, 3, 0, 2] * 3 + [0] * 35)
    po = one_sku_draft(make_terms("SLOW", 24, 12_000), history, stock=(6, 0))
    assert po.lines == [] and po.held_lines == []


def test_dying_sku_with_no_stock_asks_instead_of_buying_a_case() -> None:
    history = series("SLOW", [2, 0, 1, 0, 3, 0, 2] * 3 + [0] * 35)
    po = one_sku_draft(make_terms("SLOW", 24, 12_000), history)
    (held,) = po.held_lines
    assert R.CASE_EXCEEDS_CAP in held.reason_codes


def test_tsb_line_explains_the_stop() -> None:
    history = series("SLOW", [20, 0, 10, 0, 30, 0, 20] * 3 + [0] * 21)
    po = one_sku_draft(make_terms("SLOW", 2, 1_000), history)
    (line,) = po.lines
    assert line.forecast.method is ForecastMethod.TSB
    assert R.DEMAND_STOPPED in line.reason_codes
    assert "No sale in the last 21 days" in line.reason_en


def test_estimated_history_caps_confidence() -> None:
    history = DemandHistory(
        sku_id="STEADY",
        end_on=TODAY,
        pieces=(10,) * 56,
        source=DemandSource.CUSTOMER_HISTORY,
    )
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), history)
    (line,) = po.lines
    assert R.ESTIMATED_HISTORY in line.reason_codes
    assert line.confidence.level is ConfidenceLevel.MEDIUM


def test_trigger_shortfall_becomes_a_backorder() -> None:
    order = make_order("ORD-1", [("STEADY", 48, 12, LineStatus.PART_FILLED)])
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, trigger_order=order)
    (line,) = po.lines
    assert line.math.backorder_pieces == 36
    assert line.cases == 8  # 50 + 36 = 86 pieces -> 8 cases of 12
    assert R.BACKORDER_ADDED in line.reason_codes
    assert po.trigger_order_id == "ORD-1"


def test_shortfall_on_unsupplied_sku_is_asked() -> None:
    order = make_order("ORD-2", [("OTHER", 24, 0, LineStatus.OUT_OF_STOCK)])
    po = one_sku_draft(make_terms("STEADY", 12, 12_000), STEADY, trigger_order=order)
    assert any(q.sku_id == "OTHER" and q.code is R.MISSING_DATA for q in po.questions)
    assert any(f.code is R.MISSING_DATA for f in po.findings)


def test_ask_for_unsupplied_sku_and_unknown_catalogue_sku_are_asked() -> None:
    world = make_world([make_sku("STEADY", "Item STEADY", "general", 12)], {})
    terms = {
        "STEADY": make_terms("STEADY", 12, 12_000),
        "GHOST": make_terms("GHOST", 12, 12_000),
    }
    ask = CompanyAsk(sku_id="ELSEWHERE", cases=3)
    po = draft_purchase_order(
        world, {"STEADY": STEADY}, terms, ReplenishmentPolicy(), company_asks=[ask]
    )
    asked = {q.sku_id for q in po.questions}
    assert asked == {"ELSEWHERE", "GHOST"}
    assert all(f.action is FindingAction.HOLD_LINE for f in po.findings[1:])


def test_multiple_suppliers_are_refused() -> None:
    world = make_world([make_sku("A", "A", "general", 12)], {})
    terms = {
        "A": make_terms("A", 12, 1_000),
        "B": make_terms("B", 12, 1_000).model_copy(update={"supplier_id": "OTHER"}),
    }
    with pytest.raises(ValueError, match="exactly one supplier"):
        draft_purchase_order(world, {}, terms, ReplenishmentPolicy())


def test_uplift_above_cap_is_refused() -> None:
    with pytest.raises(ValueError, match="exceeds the cap"):
        ReplenishmentPolicy(
            uplifts=(
                DemandUplift(
                    label="Diwali", factor=2.0, starts_on=TODAY, ends_on=TODAY, categories=("x",)
                ),
            )
        )
