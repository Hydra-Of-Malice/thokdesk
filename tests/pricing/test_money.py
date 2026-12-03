"""Paise arithmetic and Indian-format rendering."""

from __future__ import annotations

import pytest

from thokdesk.pricing import format_inr
from thokdesk.pricing.money import (
    ceil_div,
    ceil_to_rupee,
    round_half_up_div,
    round_half_up_to_rupee,
)


@pytest.mark.parametrize(
    ("paise", "text"),
    [
        (0, "₹0"),
        (99, "₹0.99"),
        (100, "₹1"),
        (12650, "₹126.50"),
        (100000, "₹1,000"),
        (1265000, "₹12,650"),
        (12650000, "₹1,26,500"),
        (1234567890, "₹1,23,45,678.90"),
        (-100000, "-₹1,000"),
        (-5, "-₹0.05"),
    ],
)
def test_format_inr_uses_indian_grouping(paise: int, text: str) -> None:
    assert format_inr(paise) == text


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [(5, 2, 3), (3, 2, 2), (7, 4, 2), (1, 4, 0), (0, 3, 0), (-5, 2, -2), (-7, 4, -2)],
)
def test_round_half_up_div(numerator: int, denominator: int, expected: int) -> None:
    assert round_half_up_div(numerator, denominator) == expected


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"), [(5, 2, 3), (4, 2, 2), (1, 100, 1), (-5, 2, -2)]
)
def test_ceil_div(numerator: int, denominator: int, expected: int) -> None:
    assert ceil_div(numerator, denominator) == expected


@pytest.mark.parametrize("helper", [ceil_div, round_half_up_div])
def test_division_helpers_reject_non_positive_denominators(helper) -> None:
    with pytest.raises(ValueError):
        helper(1, 0)


@pytest.mark.parametrize(
    ("paise", "half_up", "ceiling"),
    [(12500, 12500, 12500), (12501, 12500, 12600), (12549, 12500, 12600), (12550, 12600, 12600)],
)
def test_rupee_rounding(paise: int, half_up: int, ceiling: int) -> None:
    assert round_half_up_to_rupee(paise) == half_up
    assert ceil_to_rupee(paise) == ceiling
