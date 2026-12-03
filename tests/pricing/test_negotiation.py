"""evaluate_ask bands, counters, rounds and owner approval."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.pricing.synthetic import (
    BISCUIT,
    BISCUIT_AGENT_COUNTER,
    BISCUIT_FLOOR,
    GUPTA,
    NOODLES,
    NOW,
    SECRET,
    FakeClock,
    make_ask,
    make_catalogue,
    make_price_book,
)
from thokdesk.domain import Customer, PriceBand, PricingPolicy, ReasonCode
from thokdesk.pricing import FloorViolationError, PriceEngine, PricingError
from thokdesk.pricing.negotiation import (
    agent_counter_paise,
    agent_edge_paise,
    owner_recommendation_paise,
)

UPI = "upi_on_delivery"


def _engine(clock: FakeClock, **book_kwargs) -> PriceEngine:
    return PriceEngine(
        make_price_book(**book_kwargs), make_catalogue(), offer_secret=SECRET, now=clock
    )


@pytest.mark.parametrize(
    ("ask", "band", "counter", "conditions", "needs_owner"),
    [
        (14400, PriceBand.AUTO, 12650, [], False),  # at MRP: accept at the slab, not the ask
        (13000, PriceBand.AUTO, 12650, [], False),
        (12650, PriceBand.AUTO, 12650, [], False),
        (12649, PriceBand.AGENT, 12649, [UPI], False),  # never counter below the buyer's ask
        (12600, PriceBand.AGENT, 12600, [UPI], False),
        (12524, PriceBand.AGENT, 12600, [UPI], False),  # agent edge (12523.5 rounded up)
        (12523, PriceBand.OWNER, 12600, [UPI], True),
        (BISCUIT_FLOOR, PriceBand.OWNER, 12600, [UPI], True),
        (BISCUIT_FLOOR - 1, PriceBand.REJECT, 12650, [], False),
        (11600, PriceBand.REJECT, 12650, [], False),
        (0, PriceBand.REJECT, 12650, [], False),
        (-500, PriceBand.REJECT, 12650, [], False),
    ],
)
def test_band_boundaries_for_100_cartons(
    engine: PriceEngine,
    sharma: Customer,
    ask: int,
    band: PriceBand,
    counter: int,
    conditions: list[str],
    needs_owner: bool,
) -> None:
    outcome = engine.evaluate_ask(make_ask(ask), sharma)
    assert outcome.band is band
    assert outcome.reference_price_paise == 12650
    assert outcome.counter_offer is not None
    assert outcome.counter_offer.unit_price_paise == counter
    assert outcome.counter_offer.conditions == conditions
    assert outcome.needs_owner is needs_owner
    assert (outcome.owner_recommendation_paise is not None) is needs_owner


@pytest.mark.parametrize(
    ("ask", "reasons"),
    [
        (13000, [ReasonCode.PRICE_ASK_ACCEPTED]),
        (12600, [ReasonCode.PRICE_ASK_COUNTERED]),
        (12500, [ReasonCode.PRICE_ASK_NEEDS_OWNER]),
        (11600, [ReasonCode.PRICE_ASK_REJECTED]),
        (14401, [ReasonCode.PRICE_ABOVE_MRP, ReasonCode.PRICE_ASK_REJECTED]),
    ],
)
def test_reason_codes_per_band(
    engine: PriceEngine, sharma: Customer, ask: int, reasons: list[ReasonCode]
) -> None:
    assert engine.evaluate_ask(make_ask(ask), sharma).reason_codes == reasons


def test_counter_offer_is_engine_signed_for_the_asked_quantity(
    engine: PriceEngine, sharma: Customer
) -> None:
    offer = engine.evaluate_ask(make_ask(12600, qty=120), sharma).counter_offer
    assert offer is not None
    assert offer.issued_by == "engine"
    assert offer.customer_id == sharma.customer_id
    assert offer.sku_id == BISCUIT
    assert offer.min_qty == 120
    assert offer.valid_until == NOW + timedelta(hours=24)
    assert engine.verify_offer(offer)


def test_reference_is_the_customer_override(engine: PriceEngine, gupta: Customer) -> None:
    outcome = engine.evaluate_ask(make_ask(12700, customer_id=GUPTA), gupta)
    assert outcome.reference_price_paise == 12700
    assert outcome.band is PriceBand.AUTO


def test_agent_condition_follows_the_owner_policy_order(clock: FakeClock, sharma: Customer) -> None:
    policy = PricingPolicy(agent_conditions=["full_case_quantity", UPI])
    outcome = _engine(clock, policy=policy).evaluate_ask(make_ask(12600), sharma)
    assert outcome.counter_offer is not None
    assert outcome.counter_offer.conditions == ["full_case_quantity"]


@pytest.mark.parametrize(
    "policy", [PricingPolicy(agent_conditions=[]), PricingPolicy(agent_band_bp=0)]
)
def test_no_agent_band_without_a_condition_or_a_band_width(
    clock: FakeClock, sharma: Customer, policy: PricingPolicy
) -> None:
    outcome = _engine(clock, policy=policy).evaluate_ask(make_ask(12600), sharma)
    assert outcome.band is PriceBand.OWNER
    assert outcome.counter_offer is not None
    assert outcome.counter_offer.unit_price_paise == 12650
    assert outcome.counter_offer.conditions == []


def test_agent_band_closes_when_the_floor_is_above_its_edge(
    clock: FakeClock, sharma: Customer
) -> None:
    engine = _engine(clock, biscuit_landed=12450)  # floor 12637 > agent edge 12524
    owner = engine.evaluate_ask(make_ask(12640), sharma)
    assert owner.band is PriceBand.OWNER
    assert owner.counter_offer is not None
    assert owner.counter_offer.unit_price_paise == 12650  # never a counter near the floor
    assert engine.evaluate_ask(make_ask(12600), sharma).band is PriceBand.REJECT


def test_sku_without_cost_never_concedes_on_its_own(engine: PriceEngine, sharma: Customer) -> None:
    outcome = engine.evaluate_ask(make_ask(29000, qty=10, sku_id=NOODLES), sharma)
    assert outcome.band is PriceBand.OWNER
    assert outcome.needs_owner
    assert outcome.counter_offer is not None
    assert outcome.counter_offer.unit_price_paise == 30000
    assert outcome.owner_recommendation_paise == 29500
    nonsense = engine.evaluate_ask(make_ask(0, qty=10, sku_id=NOODLES), sharma)
    assert nonsense.band is PriceBand.REJECT


def test_ask_above_mrp_is_rejected(engine: PriceEngine, sharma: Customer) -> None:
    outcome = engine.evaluate_ask(make_ask(14401), sharma)
    assert outcome.band is PriceBand.REJECT
    assert ReasonCode.PRICE_ABOVE_MRP in outcome.reason_codes
    assert outcome.counter_offer is not None
    assert outcome.counter_offer.unit_price_paise == 12650


def test_no_negotiation_below_moq(engine: PriceEngine, sharma: Customer) -> None:
    outcome = engine.evaluate_ask(make_ask(12900, qty=3), sharma)
    assert outcome.band is PriceBand.REJECT
    assert outcome.reason_codes == [
        ReasonCode.BELOW_MOQ_STANDARD_RATE,
        ReasonCode.PRICE_ASK_REJECTED,
    ]
    assert outcome.counter_offer is not None
    assert outcome.counter_offer.unit_price_paise == 13000


@pytest.mark.parametrize("round_no", [1, 2, 3])
def test_rounds_up_to_the_limit_negotiate(
    engine: PriceEngine, sharma: Customer, round_no: int
) -> None:
    outcome = engine.evaluate_ask(make_ask(12500, round_no=round_no), sharma)
    assert outcome.band is PriceBand.OWNER


@pytest.mark.parametrize("ask", [12600, 12500, 11600])
def test_past_the_round_limit_every_concession_ask_gets_the_same_answer(
    engine: PriceEngine, sharma: Customer, ask: int
) -> None:
    outcome = engine.evaluate_ask(make_ask(ask, round_no=4), sharma)
    assert outcome.band is PriceBand.REJECT
    assert outcome.reason_codes == [ReasonCode.MAX_ROUNDS_REACHED, ReasonCode.PRICE_ASK_REJECTED]
    assert outcome.counter_offer is not None
    assert outcome.counter_offer.unit_price_paise == 12650
    assert not outcome.needs_owner
    assert outcome.owner_recommendation_paise is None


def test_past_the_round_limit_the_slab_price_is_still_accepted(
    engine: PriceEngine, sharma: Customer
) -> None:
    assert engine.evaluate_ask(make_ask(12650, round_no=9), sharma).band is PriceBand.AUTO


def test_round_limit_comes_from_policy(clock: FakeClock, sharma: Customer) -> None:
    engine = _engine(clock, policy=PricingPolicy(max_negotiation_rounds=1))
    outcome = engine.evaluate_ask(make_ask(12600, round_no=2), sharma)
    assert ReasonCode.MAX_ROUNDS_REACHED in outcome.reason_codes


def test_ask_for_another_customer_is_refused(engine: PriceEngine, sharma: Customer) -> None:
    with pytest.raises(PricingError):
        engine.evaluate_ask(make_ask(12650, customer_id=GUPTA), sharma)


@pytest.mark.parametrize(
    ("ask", "band"),
    [(13800, PriceBand.OWNER), (13000, PriceBand.REJECT), (11600, PriceBand.REJECT)],
)
def test_price_book_below_floor_withholds_every_offer(
    clock: FakeClock, sharma: Customer, ask: int, band: PriceBand
) -> None:
    engine = _engine(clock, biscuit_landed=13500)  # floor 13703 > slab 12650: a book error
    outcome = engine.evaluate_ask(make_ask(ask), sharma)
    assert outcome.band is band
    assert outcome.counter_offer is None
    assert outcome.needs_owner
    assert outcome.owner_recommendation_paise is None
    assert ReasonCode.PRICE_ASK_NEEDS_OWNER in outcome.reason_codes


def test_agent_edge_and_counter_rounding() -> None:
    assert agent_edge_paise(12650, 100) == 12524  # 12523.5 rounded up, never down
    assert agent_counter_paise(12650, 12524) == 12600  # whole rupee, still below reference
    assert agent_counter_paise(12650, 12612) == 12612  # ₹127 would reach the reference


@pytest.mark.parametrize(
    ("ask", "upper", "expected"),
    [
        (12500, 12524, 12500),
        (12400, 12524, 12500),
        (BISCUIT_FLOOR, 12524, 12500),
        (12520, 12524, 12520),  # clamped to the ask
        (12000, 13000, 12500),
        (12949, 13000, 13000),  # clamped to the upper edge
    ],
)
def test_owner_recommendation_splits_the_difference(ask: int, upper: int, expected: int) -> None:
    assert owner_recommendation_paise(ask, upper) == expected


def test_owner_approve_issues_an_owner_signed_offer(engine: PriceEngine, sharma: Customer) -> None:
    outcome = engine.evaluate_ask(make_ask(12500), sharma)
    offer = engine.owner_approve(outcome, 12500)
    assert offer.issued_by == "owner"
    assert offer.unit_price_paise == 12500
    assert offer.min_qty == 100
    assert offer.conditions == []
    assert engine.verify_offer(offer)


def test_owner_approve_refuses_below_floor_without_override(
    engine: PriceEngine, sharma: Customer
) -> None:
    outcome = engine.evaluate_ask(make_ask(11600), sharma)
    with pytest.raises(FloorViolationError) as error:
        engine.owner_approve(outcome, 11600)
    message = str(error.value)
    assert "12383" not in message and "123.83" not in message and "122" not in message


def test_owner_can_override_the_floor_explicitly(engine: PriceEngine, sharma: Customer) -> None:
    outcome = engine.evaluate_ask(make_ask(11600), sharma)
    offer = engine.owner_approve(outcome, 11600, override_floor=True)
    assert offer.unit_price_paise == 11600
    assert engine.verify_offer(offer)


@pytest.mark.parametrize("price", [14401, 0, -100])
def test_owner_approve_never_exceeds_mrp_or_goes_non_positive(
    engine: PriceEngine, sharma: Customer, price: int
) -> None:
    outcome = engine.evaluate_ask(make_ask(12500), sharma)
    with pytest.raises(PricingError):
        engine.owner_approve(outcome, price, override_floor=True)


def test_sign_offer_validates_issuer_mrp_and_floor(engine: PriceEngine, sharma: Customer) -> None:
    offer = engine.evaluate_ask(make_ask(12650), sharma).counter_offer
    assert offer is not None
    assert engine.sign_offer(offer).signature == offer.signature
    for bad, error in [
        (offer.model_copy(update={"issued_by": "llm"}), PricingError),
        (offer.model_copy(update={"unit_price_paise": 14401}), PricingError),
        (offer.model_copy(update={"unit_price_paise": 11600}), FloorViolationError),
        (
            offer.model_copy(update={"unit_price_paise": 11600, "issued_by": "owner"}),
            FloorViolationError,
        ),
    ]:
        with pytest.raises(error):
            engine.sign_offer(bad)


def test_agent_counter_constant_matches_engine(engine: PriceEngine, sharma: Customer) -> None:
    offer = engine.evaluate_ask(make_ask(12530), sharma).counter_offer
    assert offer is not None
    assert offer.unit_price_paise == BISCUIT_AGENT_COUNTER
