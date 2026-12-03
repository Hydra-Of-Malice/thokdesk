"""ABC classes and the Syntetos-Boylan-Croston demand-pattern cut-offs."""

from __future__ import annotations

import math

import pytest

from thokdesk.replenishment import AbcClass, DemandPattern, abc_classes, demand_pattern
from thokdesk.replenishment.classify import ADI_CUTOFF, CV2_CUTOFF, classify_pattern


def test_cutoffs_match_the_notes() -> None:
    assert ADI_CUTOFF == 1.32
    assert CV2_CUTOFF == 0.49


@pytest.mark.parametrize(
    ("adi", "cv2", "expected"),
    [
        (1.31, 0.48, DemandPattern.SMOOTH),
        (1.32, 0.48, DemandPattern.INTERMITTENT),  # ADI at the cut-off is not frequent
        (1.31, 0.49, DemandPattern.ERRATIC),  # CV² at the cut-off is not steady
        (1.32, 0.49, DemandPattern.LUMPY),
        (1.0, 0.0, DemandPattern.SMOOTH),
        (5.0, 2.0, DemandPattern.LUMPY),
    ],
)
def test_classify_pattern_cutoffs(adi: float, cv2: float, expected: DemandPattern) -> None:
    assert classify_pattern(adi, cv2) is expected


@pytest.mark.parametrize(
    ("pieces", "adi", "cv2", "expected"),
    [
        ([5, 5, 5, 5], 1.0, 0.0, DemandPattern.SMOOTH),
        ([0, 4, 0, 4], 2.0, 0.0, DemandPattern.INTERMITTENT),
        ([1, 9, 1, 9], 1.0, 0.64, DemandPattern.ERRATIC),  # var 16 / mean² 25
        ([0, 1, 0, 9], 2.0, 0.64, DemandPattern.LUMPY),
    ],
)
def test_demand_pattern_stats(
    pieces: list[int], adi: float, cv2: float, expected: DemandPattern
) -> None:
    stats = demand_pattern(pieces)
    assert stats.adi == pytest.approx(adi)
    assert stats.cv2 == pytest.approx(cv2)
    assert stats.pattern is expected


def test_demand_pattern_no_demand() -> None:
    stats = demand_pattern([0, 0, 0])
    assert stats.pattern is DemandPattern.NO_DEMAND
    assert math.isinf(stats.adi)
    assert stats.nonzero_periods == 0


def test_abc_by_cumulative_value() -> None:
    classes = abc_classes({"a": 800, "b": 150, "c": 50})
    assert classes == {"a": AbcClass.A, "b": AbcClass.B, "c": AbcClass.C}


def test_abc_top_sku_is_always_a_and_zero_value_is_c() -> None:
    classes = abc_classes({"big": 990, "mid": 60, "small": 10, "none": 0})
    assert classes["big"] is AbcClass.A  # 93% of value, but nothing comes before it
    assert classes["mid"] is AbcClass.B  # 93.4% of value comes before it
    assert classes["small"] is AbcClass.C  # 99% comes before it
    assert classes["none"] is AbcClass.C


def test_abc_ties_break_by_sku_id() -> None:
    classes = abc_classes({"y": 100, "x": 100, "z": 100, "w": 100, "v": 100})
    # 20% each: v, w, x, y are A (shares before: 0, 20, 40, 60%), z is B (80% before it)
    assert [classes[k] for k in "vwxyz"] == [AbcClass.A] * 4 + [AbcClass.B]


def test_abc_empty_or_zero_total() -> None:
    assert abc_classes({}) == {}
    assert abc_classes({"a": 0}) == {"a": AbcClass.C}
