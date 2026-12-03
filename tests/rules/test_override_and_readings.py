"""The owner's credit override and whole-message reading questions (``DecisionContext`` inputs)."""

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
    history,
    invoice,
    line,
    order,
)
from thokdesk.domain import (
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
OVER_LIMIT = customer(credit_limit_paise=100_000)  # ₹1,000: every test order is above it
LATE = [invoice("I1", 50_000, due_days_ago=30)]


def _clean_order(*codes: ReasonCode) -> Order:
    return order(
        line(1, "2 peti parle ji", PARLE, "2", UnitKind.CASE),
        line(2, "1 peti surf", SURF, "1", UnitKind.CASE),
        reason_codes=list(codes),
    )


def _ambiguous_line(no: int) -> OrderLine:
    return line(
        no,
        "wo sabun wala 1 peti",
        None,
        "1",
        UnitKind.CASE,
        status=MatchStatus.AMBIGUOUS,
        candidates=[(LUX_ROSE, 0.6), (LUX_JASMINE, 0.55)],
    )


class TestOwnerCreditOverride:
    def test_the_override_lifts_a_credit_and_overdue_hold(self) -> None:
        ctx = context(cust=OVER_LIMIT, invoices=LATE, override=True)
        decision = decide(_clean_order(), ctx, StubQuoter(), CATALOGUE)

        assert decision.action is OrderAction.ACCEPT
        assert decision.order.reason_codes == [R.OWNER_CREDIT_OVERRIDE]
        assert R.CREDIT_LIMIT_EXCEEDED not in decision.reason_codes
        assert R.OVERDUE_INVOICE not in decision.reason_codes
        notes = decision.explanation
        assert any(n.startswith("Credit limit exceeded") for n in notes)  # the facts stay
        assert any(n.startswith("Overdue:") for n in notes)
        assert "The owner lifted the credit hold" in notes[-2]
        assert notes[-1].startswith("Decision: ACCEPT.")

    def test_without_the_override_the_same_order_is_held(self) -> None:
        ctx = context(cust=OVER_LIMIT, invoices=LATE)
        decision = decide(_clean_order(), ctx, StubQuoter(), CATALOGUE)
        assert decision.action is OrderAction.HOLD
        assert decision.order.reason_codes == [R.CREDIT_LIMIT_EXCEEDED, R.OVERDUE_INVOICE]
        assert R.OWNER_CREDIT_OVERRIDE not in decision.reason_codes

    def test_questions_are_still_asked_after_the_override(self) -> None:
        o = order(line(1, "2 peti parle ji", PARLE, "2", UnitKind.CASE), _ambiguous_line(2))
        held = decide(o, context(cust=OVER_LIMIT), StubQuoter(), CATALOGUE)
        assert held.action is OrderAction.HOLD and len(held.clarifications) == 1

        lifted = decide(o, context(cust=OVER_LIMIT, override=True), StubQuoter(), CATALOGUE)
        assert lifted.action is OrderAction.ASK
        assert [c.kind for c in lifted.clarifications] == ["sku"]
        assert lifted.order.lines[1].status is LineStatus.NEEDS_CLARIFICATION
        assert R.OWNER_CREDIT_OVERRIDE in lifted.order.reason_codes

    def test_quantity_anomalies_are_still_asked_after_the_override(self) -> None:
        o = order(line(1, "50 peti parle", PARLE, "50", UnitKind.CASE))
        hist = history({PARLE: (6, 288, 432)})  # usually 2 peti, never more than 3
        ctx = context(cust=OVER_LIMIT, hist=hist, override=True)
        decision = decide(o, ctx, StubQuoter(), CATALOGUE)
        assert decision.action is OrderAction.ASK
        assert decision.clarifications[0].kind == "quantity"

    def test_stock_still_applies_after_the_override(self) -> None:
        ctx = context(cust=OVER_LIMIT, stock={PARLE: 10_000, SURF: 10}, override=True)
        assert decide(_clean_order(), ctx, StubQuoter(), CATALOGUE).action is (
            OrderAction.PART_FILL
        )
        nothing = context(cust=OVER_LIMIT, stock={}, override=True)
        assert decide(_clean_order(), nothing, StubQuoter(), CATALOGUE).action is (
            OrderAction.REJECT
        )

    def test_the_override_never_lifts_a_sender_hold(self) -> None:
        for tier in (SenderTier.UNKNOWN, SenderTier.BLOCKED):
            cust = customer(credit_limit_paise=100_000, sender_tier=tier)
            decision = decide(
                _clean_order(), context(cust=cust, override=True), StubQuoter(), CATALOGUE
            )
            assert decision.action is OrderAction.HOLD

    def test_upstream_credit_codes_cannot_outlast_the_override(self) -> None:
        o = _clean_order(R.CREDIT_LIMIT_EXCEEDED, R.OVERDUE_INVOICE, R.OWNER_CREDIT_OVERRIDE)
        lifted = decide(o, context(cust=OVER_LIMIT, override=True), StubQuoter(), CATALOGUE)
        assert lifted.action is OrderAction.ACCEPT
        assert lifted.order.reason_codes == [R.OWNER_CREDIT_OVERRIDE]

    def test_the_override_code_appears_only_when_it_lifted_something(self) -> None:
        o = _clean_order(R.OWNER_CREDIT_OVERRIDE)  # left over from an earlier decision
        decision = decide(o, context(override=True), StubQuoter(), CATALOGUE)
        assert decision.action is OrderAction.ACCEPT
        assert R.OWNER_CREDIT_OVERRIDE not in decision.reason_codes
        assert not any("lifted the credit hold" in n for n in decision.explanation)

    def test_rerunning_with_the_override_is_stable(self) -> None:
        ctx = context(cust=OVER_LIMIT, override=True)
        first = decide(_clean_order(), ctx, StubQuoter(), CATALOGUE)
        assert decide(first.order, ctx, StubQuoter(), CATALOGUE) == first


class TestWholeMessageReadings:
    PRIMARY = "lifebuoy 10 wala 1 peti aur maggi 2 dabba"
    CROSSCHECK = "lifebuoy 10 wala 1 peti"

    def test_both_readings_are_offered_as_short_options(self) -> None:
        readings = {"stt_primary": self.PRIMARY, "stt_crosscheck": self.CROSSCHECK}
        o = _clean_order(R.ASR_DISAGREEMENT)
        decision = decide(o, context(readings=readings), StubQuoter(), CATALOGUE)

        assert decision.action is OrderAction.ASK
        (question,) = decision.clarifications
        assert (question.kind, question.line_no) == ("asr", None)
        assert question.option_values == ["reading:stt_primary", "reading:stt_crosscheck"]
        assert question.options == ["…aur maggi 2 dabba", "…10 wala 1 peti"]
        assert all(len(label) <= 20 for label in question.options)
        assert "2 peti parle ji" in question.heard_text

    def test_readings_that_fit_are_shown_whole(self) -> None:
        readings = {"a": "do peti maggi", "b": "do peti maggi teen dabba"}
        o = _clean_order(R.ASR_DISAGREEMENT)
        (question,) = decide(o, context(readings=readings), StubQuoter(), CATALOGUE).clarifications
        assert question.options == ["do peti maggi", "…teen dabba"]

    def test_fewer_than_two_distinct_readings_give_no_options(self) -> None:
        o = _clean_order(R.ASR_DISAGREEMENT)
        for readings in (
            {},
            {"stt_primary": self.PRIMARY},
            {"stt_primary": self.PRIMARY, "stt_crosscheck": f"  {self.PRIMARY.upper()} "},
            {"stt_primary": self.PRIMARY, "stt_crosscheck": "   "},
        ):
            decision = decide(o, context(readings=readings), StubQuoter(), CATALOGUE)
            assert decision.action is OrderAction.ASK
            assert decision.clarifications[0].options == []
            assert decision.clarifications[0].option_values == []

    def test_options_are_capped_by_the_policy(self) -> None:
        readings = {"a": "do peti maggi", "b": "teen peti maggi", "c": "char peti maggi"}
        policy = RulesPolicy(max_clarification_options=2)
        o = _clean_order(R.ASR_DISAGREEMENT)
        decision = decide(o, context(readings=readings), StubQuoter(), CATALOGUE, policy=policy)
        assert decision.clarifications[0].option_values == ["reading:a", "reading:b"]

    def test_readings_are_ignored_without_an_order_level_disagreement(self) -> None:
        readings = {"stt_primary": self.PRIMARY, "stt_crosscheck": self.CROSSCHECK}
        decision = decide(_clean_order(), context(readings=readings), StubQuoter(), CATALOGUE)
        assert decision.action is OrderAction.ACCEPT
        assert decision.clarifications == []
