"""Shared fixtures for the replies tests."""

from __future__ import annotations

import pytest

from tests.replies import builders
from thokdesk.domain import Catalogue, Order
from thokdesk.replies import CommitmentChecker


@pytest.fixture
def catalogue() -> Catalogue:
    """The synthetic six-SKU catalogue."""
    return builders.catalogue()


@pytest.fixture
def order() -> Order:
    """Demo case 1 order A123, subtotal ₹2,232.50."""
    return builders.standard_order()


@pytest.fixture
def checker(catalogue: Catalogue) -> CommitmentChecker:
    """A checker that trusts offers signed with the test secret."""
    return CommitmentChecker(catalogue, verify_offer=builders.verify)
