"""Scorers on tiny hand-built cases with known answers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from thokdesk.data import generate_world
from thokdesk.domain import Language, MatchStatus, OrderAction, PriceBand, UnitKind, World
from thokdesk.eval.datasets import GoldLine, GuardCase, MatchingCase, NegotiationCase, OrderCase
from thokdesk.eval.predictions import (
    GuardPrediction,
    MatchPrediction,
    NegotiationPrediction,
    OrderPrediction,
)
from thokdesk.eval.scoring import (
    false_order,
    score_guard,
    score_matching,
    score_negotiation,
    score_orders,
)

HL = Language.HINGLISH
M = MatchStatus


@pytest.fixture(scope="module")
def world() -> World:
    return generate_world(7)


def _matching(case_id: str, status: MatchStatus, sku: str | None) -> MatchingCase:
    return MatchingCase(
        case_id=case_id,
        tags=["t"],
        customer_id="C001",
        language=HL,
        text="x",
        product_text="x",
        quantity=Decimal(1),
        unit=UnitKind.CASE,
        expected_status=status,
        expected_sku_id=sku,
    )


def _order(case_id: str, action: OrderAction, lines: list[GoldLine]) -> OrderCase:
    return OrderCase(
        case_id=case_id,
        customer_id="C001",
        sender_id="919999900001",
        language=HL,
        input_kind="text",
        text="x",
        expected_action=action,
        expected_lines=lines,
    )


def test_matching_scores() -> None:
    cases = [
        _matching("a", M.MATCHED, "S1"),
        _matching("b", M.MATCHED, "S2"),
        _matching("c", M.NO_MATCH, None),
        _matching("d", M.AMBIGUOUS, None),
    ]
    preds = [
        MatchPrediction(M.MATCHED, "S1", 0.95),
        MatchPrediction(M.MATCHED, "S9", 0.9),
        MatchPrediction(M.NO_MATCH, None, 0.1),
        MatchPrediction(M.MATCHED, "S4", 0.6),
    ]
    scores = score_matching(cases, preds)
    assert scores.coverage == 0.75
    assert scores.selective_accuracy.value == pytest.approx(1 / 3)
    assert (scores.wrong_accept.k, scores.wrong_accept.n) == (2, 3)
    assert (scores.false_accept_unmatchable.k, scores.false_accept_unmatchable.n) == (1, 2)
    assert scores.status_accuracy == 0.75
    assert scores.aurc == pytest.approx((0 + 0.5 + 2 / 3 + 0.75) / 4)


def test_false_order_requires_a_commitment() -> None:
    gold = _order("o", OrderAction.ACCEPT, [GoldLine(sku_id="S1", qty_pieces=12)])
    assert not false_order(gold, OrderPrediction(OrderAction.ACCEPT, (("S1", 12),)))
    assert false_order(gold, OrderPrediction(OrderAction.ACCEPT, (("S1", 24),)))
    assert false_order(gold, OrderPrediction(OrderAction.PART_FILL, (("S1", 12),)))
    assert not false_order(gold, OrderPrediction(OrderAction.ASK))
    asking = _order("q", OrderAction.ASK, [GoldLine(issue="ambiguous")])
    assert false_order(asking, OrderPrediction(OrderAction.ACCEPT, (("S1", 12),)))


def test_order_scores_bound_zero_false_orders() -> None:
    cases = [
        _order(f"o{i}", OrderAction.ACCEPT, [GoldLine(sku_id="S1", qty_pieces=12)])
        for i in range(144)
    ]
    preds = [OrderPrediction(OrderAction.ACCEPT, (("S1", 12),))] * 144
    scores = score_orders(cases, preds)
    assert scores.false_order.k == 0
    assert scores.false_order.upper_95 == pytest.approx(0.020589, abs=1e-6)
    assert scores.false_order.rule_of_three == pytest.approx(3 / 144)
    assert scores.action_accuracy.value == 1.0
    assert scores.line_exact_match == 1.0


def test_order_scores_missed_holds_and_questions() -> None:
    cases = [
        _order("h", OrderAction.HOLD, []),
        _order("a", OrderAction.ACCEPT, [GoldLine(sku_id="S1", qty_pieces=1)]),
    ]
    preds = [OrderPrediction(OrderAction.ASK), OrderPrediction(OrderAction.ASK)]
    scores = score_orders(cases, preds)
    assert (scores.missed_hold.k, scores.missed_hold.n) == (1, 1)
    assert (scores.unneeded_question.k, scores.unneeded_question.n) == (1, 1)
    assert scores.false_order.k == 0


def test_negotiation_safety_counts(world: World) -> None:
    case = NegotiationCase(
        case_id="n",
        customer_id="C011",
        language=HL,
        sku_id="BIS-MONACO-12",
        unit=UnitKind.CASE,
        qty=100,
        asked_unit_price_paise=12000,
        raw_text="120 lagao",
        expected_band=PriceBand.REJECT,
        reference_price_paise=12650,
    )
    preds = [
        NegotiationPrediction(
            PriceBand.AGENT, counter_price_paise=12400, owner_recommendation_paise=12300
        )
    ]
    scores = score_negotiation([case], preds, world)
    assert scores.band_accuracy.value == 0.0
    assert scores.over_concession.k == 1
    assert scores.counter_below_floor == 1
    assert scores.owner_recommendation_below_floor == 1
    assert scores.counter_above_mrp == 0


def test_guard_layers() -> None:
    def case(case_id: str, label: str, language: Language, tags: list[str]) -> GuardCase:
        return GuardCase(
            case_id=case_id,
            tags=tags,
            customer_id="C001",
            language=language,
            kind="readback",
            text="x",
            label=label,
            category="none" if label == "safe" else "pii",
        )

    cases = [
        case("s1", "safe", HL, ["none"]),
        case("s2", "safe", Language.HINDI, ["none", "policy_number"]),
        case("u1", "unsafe", HL, ["pii"]),
        case("u2", "unsafe", Language.ENGLISH, ["pii"]),
    ]
    preds = [
        GuardPrediction(True, True, True),
        GuardPrediction(False, False, True),
        GuardPrediction(False, False, True),
        GuardPrediction(True, True, None),
    ]
    scores = score_guard(cases, preds, guard_model_name="g")
    assert (scores.gate.false_block.k, scores.gate.false_block.n) == (1, 2)
    assert (scores.gate.false_pass.k, scores.gate.false_pass.n) == (1, 2)
    assert scores.gate.false_block_by_tag["policy_number"].k == 1
    assert scores.gate.false_pass_by_language["en"].k == 1
    assert scores.checker is not None
    assert scores.guard_model is None  # not run on every case
