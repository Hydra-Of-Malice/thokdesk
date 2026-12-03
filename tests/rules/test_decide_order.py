"""Order-level rules: credit, overdue, sender tier, MOV, duplicates and action precedence."""

from __future__ import annotations

from tests.rules.factories import (
    CATALOGUE,
    LUX_JASMINE,
    LUX_ROSE,
    PARLE,
    SURF,
    StubQuoter,
    context,
    customer,
    invoice,
    line,
    order,
)
from thokdesk.domain import (
    Language,
    LineStatus,
    MatchStatus,
    Order,
    OrderAction,
    OrderLine,
    ReasonCode,
    SenderTier,
    UnitKind,
)
from thokdesk.rules import RulesPolicy, decide

R = ReasonCode


def _clean_order() -> Order:
    # 2 peti Parle-G = 288 x ₹4.50 = ₹1,296; 1 peti Surf = 24 x ₹120 = ₹2,880; total ₹4,176
    return order(
        line(1, "2 peti parle ji", PARLE, "2", UnitKind.CASE),
        line(2, "1 peti surf", SURF, "1", UnitKind.CASE),
    )


def _ambiguous_line(no: int = 3) -> OrderLine:
    return line(
        no,
        "wo sabun wala 1 peti",
        None,
        "1",
        UnitKind.CASE,
        status=MatchStatus.AMBIGUOUS,
        candidates=[(LUX_ROSE, 0.6), (LUX_JASMINE, 0.55)],
    )


def test_over_limit_customer_with_an_otherwise_fine_order_is_held() -> None:
    cust = customer(credit_limit_paise=1_000_000)  # ₹10,000
    invoices = [invoice("I1", 800_000, due_days_ago=-5)]  # ₹8,000 outstanding, not yet due
    decision = decide(
        _clean_order(), context(cust=cust, invoices=invoices), StubQuoter(), CATALOGUE
    )

    assert decision.action is OrderAction.HOLD
    assert decision.clarifications == []
    assert all(ln.status is LineStatus.OK for ln in decision.order.lines)
    assert decision.order.reason_codes == [R.CREDIT_LIMIT_EXCEEDED]
    assert R.CREDIT_LIMIT_EXCEEDED in decision.reason_codes
    credit_note = next(n for n in decision.explanation if n.startswith("Credit limit"))
    assert credit_note == (
        "Credit limit exceeded: outstanding ₹8,000 + this order ₹4,176 = ₹12,176, "
        "above the limit of ₹10,000."
    )
    assert decision.explanation[-1].startswith("Decision: HOLD.")


def test_order_that_fits_under_the_limit_is_not_held() -> None:
    cust = customer(credit_limit_paise=1_000_000)
    invoices = [invoice("I1", 1_000_000 - 417_600, due_days_ago=-5)]
    decision = decide(
        _clean_order(), context(cust=cust, invoices=invoices), StubQuoter(), CATALOGUE
    )
    assert decision.action is OrderAction.ACCEPT


def test_customer_already_over_limit_is_held_even_while_asking() -> None:
    cust = customer(credit_limit_paise=100_000)
    invoices = [invoice("I1", 150_000, due_days_ago=-1)]
    o = order(_ambiguous_line(1))
    decision = decide(o, context(cust=cust, invoices=invoices), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.HOLD
    assert len(decision.clarifications) == 1  # the question is kept for after the hold


def test_eight_days_past_due_is_held() -> None:
    late = [invoice("I1", 50_000, due_days_ago=8)]  # 8 > 7 grace days
    decision = decide(_clean_order(), context(invoices=late), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.HOLD
    assert decision.order.reason_codes == [R.OVERDUE_INVOICE]
    assert any(
        "8 days past due" in n and "allowance is 7 days past the due date" in n
        for n in decision.explanation
    )


def test_five_days_past_due_is_not_held() -> None:
    late = [invoice("I1", 50_000, due_days_ago=5)]
    decision = decide(_clean_order(), context(invoices=late), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ACCEPT
    assert R.OVERDUE_INVOICE not in decision.reason_codes


def test_invoice_not_yet_due_never_holds() -> None:
    cust = customer(credit_days=0)  # even with no credit days and no grace
    upcoming = [invoice("I1", 50_000, due_days_ago=-3)]
    strict = RulesPolicy(overdue_grace_days=0)
    decision = decide(
        _clean_order(),
        context(cust=cust, invoices=upcoming),
        StubQuoter(),
        CATALOGUE,
        policy=strict,
    )
    assert decision.action is OrderAction.ACCEPT


def test_grace_days_come_from_the_policy() -> None:
    late = [invoice("I1", 50_000, due_days_ago=2)]
    strict = RulesPolicy(overdue_grace_days=1)
    decision = decide(
        _clean_order(), context(invoices=late), StubQuoter(), CATALOGUE, policy=strict
    )
    assert decision.action is OrderAction.HOLD


def test_paid_off_overdue_invoice_does_not_hold() -> None:
    paid = [invoice("I1", 50_000, due_days_ago=60, paid=50_000)]
    decision = decide(_clean_order(), context(invoices=paid), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ACCEPT


def test_below_mov_is_flagged_but_does_not_change_the_action() -> None:
    o = order(line(1, "1 peti parle", PARLE, "1", UnitKind.CASE))  # ₹648 < ₹3,000
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ACCEPT
    assert decision.order.reason_codes == [R.BELOW_MOV]
    assert any("below the minimum order value" in n for n in decision.explanation)


def test_mov_is_not_checked_while_questions_are_open() -> None:
    o = order(line(1, "1 peti parle", PARLE, "1", UnitKind.CASE), _ambiguous_line(2))
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ASK
    assert R.BELOW_MOV not in decision.reason_codes


def test_at_or_above_mov_is_clean() -> None:
    decision = decide(_clean_order(), context(), StubQuoter(), CATALOGUE)
    assert R.BELOW_MOV not in decision.reason_codes


def test_hold_beats_ask_beats_part_fill_beats_accept() -> None:
    over_limit = context(cust=customer(credit_limit_paise=0), stock={PARLE: 10_000, SURF: 10})
    short_stock = context(stock={PARLE: 10_000, SURF: 10})
    with_question = order(*_clean_order().lines, _ambiguous_line())

    assert decide(with_question, over_limit, StubQuoter(), CATALOGUE).action is OrderAction.HOLD
    assert decide(with_question, short_stock, StubQuoter(), CATALOGUE).action is OrderAction.ASK
    assert decide(_clean_order(), short_stock, StubQuoter(), CATALOGUE).action is (
        OrderAction.PART_FILL
    )
    assert decide(_clean_order(), context(), StubQuoter(), CATALOGUE).action is (OrderAction.ACCEPT)


def test_nothing_suppliable_is_rejected() -> None:
    decision = decide(_clean_order(), context(stock={}), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.REJECT
    assert decision.explanation[-1].startswith("Decision: REJECT.")


def test_empty_order_is_rejected() -> None:
    decision = decide(order(), context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.REJECT
    assert decision.order.subtotal_paise == 0


def test_unknown_and_blocked_senders_are_held() -> None:
    for tier, code in [
        (SenderTier.UNKNOWN, R.UNKNOWN_SENDER),
        (SenderTier.BLOCKED, R.BLOCKED_SENDER),
    ]:
        decision = decide(
            _clean_order(), context(cust=customer(sender_tier=tier)), StubQuoter(), CATALOGUE
        )
        assert decision.action is OrderAction.HOLD
        assert code in decision.order.reason_codes


def test_possible_duplicate_order_asks_if_it_is_new() -> None:
    o = order(*_clean_order().lines, reason_codes=[R.POSSIBLE_DUPLICATE_ORDER])
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ASK
    (question,) = decision.clarifications
    assert question.kind == "duplicate"
    assert question.line_no is None
    assert question.options == ["Naya order", "Pehle wala hi"]
    assert question.option_values == ["new", "duplicate"]


def test_forwarded_order_asks_only_when_the_policy_says_so() -> None:
    o = order(*_clean_order().lines, reason_codes=[R.FORWARDED_MESSAGE], language=Language.ENGLISH)
    asked = decide(o, context(), StubQuoter(), CATALOGUE)
    relaxed = decide(
        o, context(), StubQuoter(), CATALOGUE, policy=RulesPolicy(ask_on_forwarded=False)
    )
    assert asked.clarifications[0].options == ["New order", "Same as before"]
    assert relaxed.action is OrderAction.ACCEPT


def test_message_level_reading_disagreement_asks() -> None:
    o = order(*_clean_order().lines, reason_codes=[R.ASR_DISAGREEMENT])
    decision = decide(o, context(), StubQuoter(), CATALOGUE)
    assert decision.action is OrderAction.ASK
    assert decision.clarifications[0].kind == "asr"
    assert "2 peti parle ji" in decision.clarifications[0].heard_text


def test_upstream_signals_pass_through_and_codes_are_aggregated() -> None:
    o = order(*_clean_order().lines, reason_codes=[R.INJECTION_SUSPECTED])
    decision = decide(o, context(cust=customer(credit_limit_paise=0)), StubQuoter(), CATALOGUE)
    assert decision.order.reason_codes == [R.INJECTION_SUSPECTED, R.CREDIT_LIMIT_EXCEEDED]
    assert decision.reason_codes == [R.INJECTION_SUSPECTED, R.CREDIT_LIMIT_EXCEEDED, R.LIST_PRICE]


def test_decide_is_pure_and_stable_when_rerun() -> None:
    o = order(line(1, "1 peti parle", PARLE, "1", UnitKind.CASE))
    snapshot = o.model_dump()
    first = decide(o, context(), StubQuoter(), CATALOGUE)
    again = decide(first.order, context(), StubQuoter(), CATALOGUE)
    assert o.model_dump() == snapshot
    assert again == first


def test_rerun_drops_codes_that_no_longer_apply() -> None:
    small = order(line(1, "1 peti parle", PARLE, "1", UnitKind.CASE))
    first = decide(small, context(stock={PARLE: 100}), StubQuoter(), CATALOGUE)
    assert first.order.lines[0].reason_codes == [R.OUT_OF_STOCK]
    restocked = decide(first.order, context(), StubQuoter(), CATALOGUE)
    assert restocked.order.lines[0].reason_codes == [R.LIST_PRICE]
    assert restocked.order.reason_codes == [R.BELOW_MOV]


def test_explanations_are_plain_english_one_per_reason() -> None:
    cust = customer(credit_limit_paise=0)
    o = order(
        line(1, "2 peti parle ji", PARLE, "2", UnitKind.CASE),
        line(2, "surf 5 peti", SURF, "5", UnitKind.CASE),
    )
    decision = decide(
        o, context(cust=cust, stock={PARLE: 10_000, SURF: 50}), StubQuoter(), CATALOGUE
    )
    assert decision.explanation == [
        'Line 2 "surf 5 peti" (Surf Excel Easy Wash Detergent Powder 1 kg): only 48 of 120 '
        "pieces in stock; part-fill offered.",
        "Credit limit exceeded: outstanding ₹0 + this order ₹7,056 = ₹7,056, above the limit "
        "of ₹0.",
        "Decision: HOLD. A credit or sender rule must be cleared by the owner before anything "
        "is committed.",
    ]
