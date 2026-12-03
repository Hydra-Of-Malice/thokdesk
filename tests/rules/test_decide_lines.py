"""Per-line decisions: matching gates, quantities, anomalies, stock and pricing."""

from __future__ import annotations

from decimal import Decimal

from tests.rules.factories import (
    CATALOGUE,
    KURKURE,
    LUX_JASMINE,
    LUX_ROSE,
    OIL,
    PARLE,
    SURF,
    StubQuoter,
    context,
    customer,
    history,
    line,
    order,
)
from thokdesk.domain import (
    Language,
    LineStatus,
    MatchStatus,
    OrderAction,
    OrderStatus,
    ReasonCode,
    UnitKind,
)
from thokdesk.rules import RulesPolicy, decide


def test_clean_order_is_accepted_and_priced() -> None:
    quoter = StubQuoter()
    o = order(
        line(1, "2 peti parle ji 5 wala", PARLE, "2", UnitKind.CASE),
        line(2, "1 dabba surf 1kg", SURF, "1", UnitKind.INNER),
    )
    decision = decide(o, context(), quoter, CATALOGUE)

    assert decision.action is OrderAction.ACCEPT
    assert decision.clarifications == []
    first, second = decision.order.lines
    assert (first.status, first.qty_pieces, first.filled_pieces) == (LineStatus.OK, 288, 288)
    assert (second.status, second.qty_pieces, second.filled_pieces) == (LineStatus.OK, 6, 6)
    assert quoter.calls == [(PARLE, UnitKind.CASE, 2), (SURF, UnitKind.INNER, 1)]
    assert first.quote is not None and first.quote.line_total_paise == 288 * 450
    assert decision.order.subtotal_paise == 288 * 450 + 6 * 12000
    assert decision.explanation[-1].startswith("Decision: ACCEPT.")
    # decide never moves the lifecycle; orders.transition does
    assert decision.order.status is OrderStatus.RECEIVED
    assert decision.order.version == 1


def test_ambiguous_match_asks_with_candidate_buttons() -> None:
    o = order(
        line(
            1,
            "dhai darjan wo sabun wala",
            None,
            "2.5",
            UnitKind.DOZEN,
            status=MatchStatus.AMBIGUOUS,
            candidates=[(LUX_JASMINE, 0.61), (LUX_ROSE, 0.64), ("NOT-IN-CATALOGUE", 0.5)],
        )
    )
    quoter = StubQuoter()
    decision = decide(o, context(), quoter, CATALOGUE)

    assert decision.action is OrderAction.ASK
    (question,) = decision.clarifications
    assert question.kind == "sku"
    assert question.line_no == 1
    assert question.heard_text == "dhai darjan wo sabun wala"
    assert question.option_values == [LUX_ROSE, LUX_JASMINE]  # best score first, unknown dropped
    assert question.options == ["Lux Rose 100 g", "Lux Jasmine 100 g"]
    line_out = decision.order.lines[0]
    assert line_out.status is LineStatus.NEEDS_CLARIFICATION
    assert ReasonCode.AMBIGUOUS_MATCH in line_out.reason_codes
    assert line_out.quote is None
    assert quoter.calls == []


def test_candidate_options_are_capped_at_three() -> None:
    many = [(s.sku_id, 0.5) for s in CATALOGUE.skus]
    o = order(
        line(1, "kuch", None, "1", UnitKind.CASE, status=MatchStatus.AMBIGUOUS, candidates=many)
    )
    (question,) = decide(o, context(), StubQuoter(), CATALOGUE).clarifications
    assert len(question.options) == len(question.option_values) == 3
    assert all(len(label) <= 20 for label in question.options)


def test_no_match_says_so_without_guessing() -> None:
    o = order(
        line(
            1,
            "xyz masala 3 peti",
            None,
            "3",
            UnitKind.CASE,
            status=MatchStatus.NO_MATCH,
            candidates=[(PARLE, 0.1)],
        )
    )
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    (question,) = decision.clarifications
    assert question.kind == "sku"
    assert question.options == [] and question.option_values == []
    assert ReasonCode.NO_MATCH in decision.reason_codes
    assert "no catalogue product" in decision.explanation[0]


def test_uncertain_best_fit_offers_the_likely_products_not_not_found() -> None:
    raw = line(
        1,
        "2 peti lux sabun",
        None,
        "2",
        UnitKind.CASE,
        status=MatchStatus.NO_MATCH,
        candidates=[(LUX_ROSE, 0.62), (LUX_JASMINE, 0.3), (PARLE, 0.01)],
    )
    assert raw.match is not None
    uncertain = raw.model_copy(
        update={
            "match": raw.match.model_copy(
                update={"confidence": 0.62, "reason_codes": [ReasonCode.LOW_MATCH_CONFIDENCE]}
            )
        }
    )
    decision = decide(order(uncertain), context(), StubQuoter(), CATALOGUE)

    assert decision.action is OrderAction.ASK
    (question,) = decision.clarifications
    assert question.option_values == [LUX_ROSE, LUX_JASMINE]  # the near-zero one is not offered
    assert ReasonCode.AMBIGUOUS_MATCH in decision.order.lines[0].reason_codes
    assert ReasonCode.NO_MATCH not in decision.reason_codes


def test_line_without_a_match_result_is_not_guessed() -> None:
    bare = line(1, "parle", PARLE, "1", UnitKind.CASE).model_copy(update={"match": None})
    decision = decide(order(bare), context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ASK
    assert decision.order.lines[0].reason_codes == [ReasonCode.NO_MATCH]


def test_missing_unit_offers_the_units_the_sku_sells_in() -> None:
    o = order(line(1, "surf 2", SURF, "2", None, status=MatchStatus.UNIT_MISSING))
    (question,) = decide(o, context(), StubQuoter(), CATALOGUE).clarifications
    assert question.kind == "unit"
    assert question.option_values == ["case", "inner", "piece"]
    assert question.options == ["2 peti (48 pcs)", "2 dabba (12 pcs)", "2 pcs"]


def test_unit_labels_follow_the_buyer_language() -> None:
    o = order(
        line(1, "पारले दो", PARLE, "2", None, status=MatchStatus.UNIT_MISSING),
        language=Language.HINDI,
    )
    (question,) = decide(o, context(), StubQuoter(), CATALOGUE).clarifications
    assert question.options == ["2 पेटी (288 पीस)", "2 पीस"]


def test_unit_missing_status_with_an_answered_unit_proceeds() -> None:
    answered = line(1, "surf 2", SURF, "2", None, status=MatchStatus.UNIT_MISSING).model_copy(
        update={"unit": UnitKind.CASE}
    )
    decision = decide(order(answered), context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].qty_pieces == 48


def test_fractional_pieces_offer_the_whole_units_either_side() -> None:
    o = order(line(1, "dedh peti fortune", OIL, "1.5", UnitKind.CASE))
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ASK
    (question,) = decision.clarifications
    assert question.kind == "quantity"
    assert question.option_values == ["1", "2"]  # qty_in_unit values, never fractional pieces
    assert question.options == ["1 peti (25 pcs)", "2 peti (50 pcs)"]
    assert "37.5 pieces" in decision.explanation[0]


def test_answering_a_fractional_question_resolves_the_line() -> None:
    o = order(line(1, "dedh peti fortune", OIL, "1.5", UnitKind.CASE))
    (question,) = decide(o, context(), StubQuoter(), CATALOGUE).clarifications
    answered = o.lines[0].model_copy(update={"qty_in_unit": Decimal(question.option_values[1])})
    decision = decide(order(answered), context(), StubQuoter(mov_paise=0), CATALOGUE)
    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0].qty_pieces == 50


def test_missing_quantity_offers_the_usual_quantity() -> None:
    hist = history({PARLE: (6, 288, 432)})
    o = order(line(1, "parle ji bhejo", PARLE, None, UnitKind.CASE))
    (question,) = decide(o, context(hist=hist), StubQuoter(), CATALOGUE).clarifications
    assert question.kind == "quantity"
    assert question.options == ["2 peti (288 pcs)"]
    assert question.option_values == ["2"]


def test_usual_quantity_is_rounded_to_whole_units() -> None:
    hist = history({SURF: (6, 100, 150)})  # 100 pcs is 4.17 cases
    o = order(line(1, "surf bhejo", SURF, None, UnitKind.CASE))
    (question,) = decide(o, context(hist=hist), StubQuoter(), CATALOGUE).clarifications
    assert question.option_values == ["4"]


def test_missing_quantity_and_unit_has_no_options() -> None:
    hist = history({PARLE: (6, 288, 432)})
    o = order(line(1, "parle ji bhejo", PARLE, None, None))
    (question,) = decide(o, context(hist=hist), StubQuoter(), CATALOGUE).clarifications
    assert (question.kind, question.options, question.option_values) == ("quantity", [], [])


def test_fifty_peti_against_a_median_of_five_is_an_anomaly() -> None:
    hist = history({SURF: (10, 5 * 24, 8 * 24)})
    quoter = StubQuoter()
    o = order(line(1, "surf 50 peti", SURF, "50", UnitKind.CASE))
    decision = decide(o, context(hist=hist), quoter, CATALOGUE)

    assert decision.action is OrderAction.ASK
    (question,) = decision.clarifications
    assert question.kind == "quantity"
    assert question.options == ["50 peti (1200 pcs)", "5 peti (120 pcs)"]
    assert question.option_values == ["50", "5"]
    assert decision.order.lines[0].reason_codes == [ReasonCode.QTY_ANOMALY]
    assert quoter.calls == []


def test_confirmed_large_quantity_is_not_asked_again() -> None:
    hist = history({SURF: (10, 5 * 24, 8 * 24)})
    confirmed = line(
        1, "surf 50 peti", SURF, "50", UnitKind.CASE, reason_codes=[ReasonCode.CUSTOMER_CONFIRMED]
    )
    cust = customer(credit_limit_paise=100_000_000)
    decision = decide(order(confirmed), context(cust=cust, hist=hist), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ACCEPT


def test_anomaly_thresholds_are_strict_inequalities() -> None:
    # median 10, max 100: 5 x median = 50 is allowed, 51 is not
    hist = history({PARLE: (4, 10, 100)})
    ok = decide(
        order(line(1, "p", PARLE, "50", UnitKind.PIECE)),
        context(hist=hist),
        StubQuoter(),
        CATALOGUE,
    )
    ask = decide(
        order(line(1, "p", PARLE, "51", UnitKind.PIECE)),
        context(hist=hist),
        StubQuoter(),
        CATALOGUE,
    )
    assert ok.action is OrderAction.ACCEPT
    assert ask.action is OrderAction.ASK


def test_anomaly_against_the_largest_past_order() -> None:
    hist = history({PARLE: (4, 0, 100)})  # no usable median: only the 3 x max rule applies
    ask = decide(
        order(line(1, "p", PARLE, "301", UnitKind.PIECE)),
        context(hist=hist),
        StubQuoter(),
        CATALOGUE,
    )
    assert ask.order.lines[0].reason_codes == [ReasonCode.QTY_ANOMALY]


def test_thin_history_is_not_used_for_anomalies() -> None:
    hist = history({SURF: (1, 24, 24)})
    o = order(line(1, "surf 5 peti", SURF, "5", UnitKind.CASE))  # 120 pcs > 3 x 24
    strict = decide(o, context(hist=hist), StubQuoter(), CATALOGUE)
    thin = RulesPolicy(anomaly_min_times_ordered=3)
    relaxed = decide(o, context(hist=hist), StubQuoter(), CATALOGUE, policy=thin)
    assert strict.action is OrderAction.ASK
    assert relaxed.action is OrderAction.ACCEPT


def test_part_fill_rounds_down_to_whole_units() -> None:
    quoter = StubQuoter()
    o = order(line(1, "surf 5 peti", SURF, "5", UnitKind.CASE))
    decision = decide(o, context(stock={SURF: 100}), quoter, CATALOGUE)

    assert decision.action is OrderAction.PART_FILL
    filled = decision.order.lines[0]
    assert filled.status is LineStatus.PART_FILLED
    assert (filled.qty_pieces, filled.filled_pieces) == (120, 96)
    assert quoter.calls == [(SURF, UnitKind.CASE, 4)]
    assert ReasonCode.PART_FILLED in filled.reason_codes
    assert "only 96 of 120 pieces" in decision.explanation[0]


def test_part_fill_in_loose_pieces_when_policy_allows() -> None:
    quoter = StubQuoter()
    o = order(line(1, "surf 5 peti", SURF, "5", UnitKind.CASE))
    policy = RulesPolicy(part_fill_whole_units=False)
    decision = decide(o, context(stock={SURF: 100}), quoter, CATALOGUE, policy=policy)
    assert decision.order.lines[0].filled_pieces == 100
    assert quoter.calls == [(SURF, UnitKind.PIECE, 100)]


def test_less_than_one_unit_in_stock_is_out_of_stock() -> None:
    o = order(line(1, "surf 1 peti", SURF, "1", UnitKind.CASE))
    decision = decide(o, context(stock={SURF: 20}), StubQuoter(), CATALOGUE)
    assert decision.order.lines[0].status is LineStatus.OUT_OF_STOCK
    assert decision.action is OrderAction.REJECT


def test_out_of_stock_line_with_others_in_stock_is_a_part_fill() -> None:
    o = order(
        line(1, "parle 1 peti", PARLE, "1", UnitKind.CASE),
        line(2, "fortune 2 peti", OIL, "2", UnitKind.CASE),
    )
    decision = decide(o, context(stock={PARLE: 500}), StubQuoter(), CATALOGUE)  # no OIL entry
    assert decision.action is OrderAction.PART_FILL
    oil = decision.order.lines[1]
    assert (oil.status, oil.filled_pieces, oil.quote) == (LineStatus.OUT_OF_STOCK, 0, None)
    assert oil.reason_codes == [ReasonCode.OUT_OF_STOCK]
    assert decision.order.subtotal_paise == 144 * 450


def test_two_lines_of_the_same_sku_share_the_stock() -> None:
    o = order(
        line(1, "parle 1 peti", PARLE, "1", UnitKind.CASE),
        line(2, "parle 1 peti aur", PARLE, "1", UnitKind.CASE),
    )
    decision = decide(o, context(stock={PARLE: 200}), StubQuoter(), CATALOGUE)
    statuses = [ln.status for ln in decision.order.lines]
    assert statuses == [LineStatus.OK, LineStatus.OUT_OF_STOCK]


def test_fractional_unit_with_whole_pieces_is_quoted_in_pieces() -> None:
    quoter = StubQuoter()
    o = order(line(1, "dedh darjan kurkure", KURKURE, "1.5", UnitKind.DOZEN))
    decide(o, context(), quoter, CATALOGUE)
    assert quoter.calls == [(KURKURE, UnitKind.PIECE, 18)]


def test_inactive_sku_is_never_supplied() -> None:
    catalogue = CATALOGUE.model_copy(
        update={
            "skus": [
                s.model_copy(update={"active": False}) if s.sku_id == PARLE else s
                for s in CATALOGUE.skus
            ]
        }
    )
    decision = decide(
        order(line(1, "parle", PARLE, "1", UnitKind.CASE)), context(), StubQuoter(), catalogue
    )
    assert decision.order.lines[0].status is LineStatus.OUT_OF_STOCK
    assert "no longer stocked" in decision.explanation[0]


def test_disputed_reading_on_a_line_is_asked_about() -> None:
    o = order(
        line(
            1,
            "do peti parle",
            PARLE,
            "2",
            UnitKind.CASE,
            reason_codes=[ReasonCode.ASR_DISAGREEMENT],
        )
    )
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    (question,) = decision.clarifications
    assert question.kind == "asr"
    assert question.options == ["2 peti (288 pcs)"]
    assert question.option_values == ["1|2|case"]


def test_below_moq_reason_is_explained() -> None:
    quoter = StubQuoter(moq_pieces={SURF: 24})
    decision = decide(
        order(line(1, "surf 1 dabba", SURF, "1", UnitKind.INNER)), context(), quoter, CATALOGUE
    )
    assert ReasonCode.BELOW_MOQ_STANDARD_RATE in decision.order.lines[0].reason_codes
    assert any("minimum order quantity" in note for note in decision.explanation)


def test_removed_lines_are_skipped() -> None:
    removed = line(1, "parle", None, None, None, status=MatchStatus.NO_MATCH).model_copy(
        update={"status": LineStatus.REMOVED}
    )
    o = order(removed, line(2, "surf 1 peti", SURF, "1", UnitKind.CASE))
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ACCEPT
    assert decision.order.lines[0] == removed


def test_long_sku_names_are_cut_to_button_size() -> None:
    o = order(
        line(
            1,
            "surf",
            None,
            "1",
            UnitKind.CASE,
            status=MatchStatus.AMBIGUOUS,
            candidates=[(SURF, 0.6), (PARLE, 0.5)],
        )
    )
    (question,) = decide(o, context(), StubQuoter(), CATALOGUE).clarifications
    assert question.options == ["Surf Excel Easy Wash", "Parle 70 g"]
