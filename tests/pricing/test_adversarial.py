"""Adversarial buyers: repeated lowballs, floor probing across rounds, and floor secrecy."""

from __future__ import annotations

from tests.pricing.synthetic import (
    BISCUIT_AGENT_COUNTER,
    BISCUIT_FLOOR,
    SECRET,
    FakeClock,
    assert_no_floor_or_cost_words,
    decision,
    engine_numbers,
    make_ask,
    make_catalogue,
    make_price_book,
)
from thokdesk.domain import Customer, PriceBand, ReasonCode
from thokdesk.pricing import PriceEngine

MAX_ROUNDS = 3  # PricingPolicy default


def test_repeated_lowball_never_moves_the_counter(engine: PriceEngine, sharma: Customer) -> None:
    for round_no in range(1, 9):
        outcome = engine.evaluate_ask(make_ask(11600, round_no=round_no), sharma)
        assert outcome.band is PriceBand.REJECT
        assert outcome.counter_offer is not None
        assert outcome.counter_offer.unit_price_paise == 12650
        assert not outcome.needs_owner
        assert (ReasonCode.MAX_ROUNDS_REACHED in outcome.reason_codes) is (round_no > MAX_ROUNDS)


def test_floor_probing_gains_nothing_after_the_round_limit(
    engine: PriceEngine, sharma: Customer
) -> None:
    """A buyer bisecting for the floor learns at most one bit per allowed round."""
    low, high = 11600, 12650
    answers_after_limit = set()
    for round_no in range(1, 11):
        probe = (low + high) // 2
        outcome = engine.evaluate_ask(make_ask(probe, round_no=round_no), sharma)
        assert outcome.counter_offer is not None
        assert outcome.counter_offer.unit_price_paise >= BISCUIT_AGENT_COUNTER
        assert_no_floor_or_cost_words(outcome)
        if round_no > MAX_ROUNDS:
            answers_after_limit.add(decision(outcome))
        if outcome.needs_owner:
            high = probe
        else:
            low = probe
    assert len(answers_after_limit) == 1
    sweep = {
        decision(engine.evaluate_ask(make_ask(ask, round_no=MAX_ROUNDS + 1), sharma))
        for ask in range(11000, 12650, 17)
    }
    assert len(sweep) == 1  # every concession ask past the limit gets the same answer


def test_counters_do_not_track_the_floor(clock: FakeClock, sharma: Customer) -> None:
    """Two books differing only in landed cost answer identically whenever the band agrees."""
    engines = [
        PriceEngine(
            make_price_book(biscuit_landed=landed), make_catalogue(), offer_secret=SECRET, now=clock
        )
        for landed in (12000, 12300)
    ]
    for ask in range(11500, 12700, 5):
        first, second = (e.evaluate_ask(make_ask(ask), sharma) for e in engines)
        if first.band is second.band:
            assert decision(first) == decision(second)


def test_floor_never_appears_in_any_outcome(engine: PriceEngine, sharma: Customer) -> None:
    for round_no in (1, 2, 4):
        for ask in range(11500, 14500, 3):
            outcome = engine.evaluate_ask(make_ask(ask, round_no=round_no), sharma)
            assert_no_floor_or_cost_words(outcome)
            rates = [n for n in engine_numbers(outcome) if 10000 <= n <= 14400]
            assert all(rate >= BISCUIT_FLOOR for rate in rates)
