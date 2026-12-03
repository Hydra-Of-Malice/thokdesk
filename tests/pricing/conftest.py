"""Fixtures for the pricing tests: a fake clock, the demo engine and demo customers."""

from __future__ import annotations

import pytest

from tests.pricing.synthetic import (
    BULK,
    GUPTA,
    SECRET,
    SHARMA,
    VERMA,
    FakeClock,
    make_catalogue,
    make_customer,
    make_price_book,
)
from thokdesk.domain import Customer, CustomerTier
from thokdesk.pricing import PriceEngine


@pytest.fixture
def clock() -> FakeClock:
    """A clock fixed at 10:00 Delhi time on 3 Dec 2026."""
    return FakeClock()


@pytest.fixture
def engine(clock: FakeClock) -> PriceEngine:
    """The demo engine with default policy."""
    return PriceEngine(make_price_book(), make_catalogue(), offer_secret=SECRET, now=clock)


@pytest.fixture
def sharma() -> Customer:
    """Retailer with no standing rate."""
    return make_customer(SHARMA)


@pytest.fixture
def gupta() -> Customer:
    """Retailer with a valid ₹127 biscuit override."""
    return make_customer(GUPTA)


@pytest.fixture
def verma() -> Customer:
    """Retailer whose override has expired."""
    return make_customer(VERMA)


@pytest.fixture
def bulk() -> Customer:
    """Wholesaler (higher MOV)."""
    return make_customer(BULK, tier=CustomerTier.WHOLESALER)
