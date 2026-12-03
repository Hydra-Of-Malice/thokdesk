"""Exact values for the statistics behind the proof table."""

from __future__ import annotations

import math

import pytest

from thokdesk.eval import metrics


def test_aurc_matches_hand_computed_example() -> None:
    # Sorted by confidence: T F T T. Risk at each coverage: 0, 1/2, 1/3, 1/4.
    value = metrics.aurc([0.9, 0.8, 0.7, 0.6], [True, False, True, True])
    assert value == pytest.approx((0 + 0.5 + 1 / 3 + 0.25) / 4)
    assert value == pytest.approx(0.2708333, abs=1e-7)


def test_aurc_is_order_free_and_perfect_ranking_is_optimal() -> None:
    confidences, correct = [0.9, 0.8, 0.7, 0.6], [True, True, True, False]
    assert metrics.aurc(confidences, correct) == pytest.approx(metrics.optimal_aurc(3, 4))
    assert metrics.excess_aurc(confidences, correct) == pytest.approx(0.0)
    assert metrics.aurc([0.6, 0.9, 0.7, 0.8], [False, True, True, True]) == pytest.approx(
        metrics.aurc(confidences, correct)
    )


def test_aurc_ties_use_the_expected_order() -> None:
    # All tied: every prefix has the overall error rate 1/2 in expectation.
    assert metrics.aurc([0.5, 0.5], [True, False]) == pytest.approx(0.5)


def test_risk_coverage_curve_ends_at_full_coverage() -> None:
    curve = metrics.risk_coverage_curve([0.9, 0.8, 0.7, 0.6], [True, False, True, True])
    assert curve[-1] == pytest.approx((1.0, 0.25))
    assert curve[0] == pytest.approx((0.25, 0.0))


def test_selective_accuracy_and_coverage() -> None:
    accepted, correct = [True, True, False, True], [True, False, False, True]
    assert metrics.coverage(accepted) == 0.75
    assert metrics.selective_accuracy(accepted, correct) == pytest.approx(2 / 3)
    assert metrics.selective_accuracy([False], [True]) is None


def test_clopper_pearson_zero_events_in_144() -> None:
    upper = metrics.clopper_pearson_upper(0, 144)
    assert upper == pytest.approx(1 - 0.05 ** (1 / 144))
    assert upper == pytest.approx(0.020589, abs=1e-6)


def test_clopper_pearson_with_events_inverts_the_binomial_tail() -> None:
    upper = metrics.clopper_pearson_upper(2, 50)
    assert metrics.binomial_cdf(2, 50, upper) == pytest.approx(0.05, abs=1e-9)
    low, high = metrics.clopper_pearson_interval(2, 50)
    assert low < 2 / 50 < high


def test_rule_of_three() -> None:
    assert metrics.rule_of_three(144) == pytest.approx(0.0208333, abs=1e-7)


def test_rate_estimate_bundles_bounds() -> None:
    estimate = metrics.rate_estimate(0, 144)
    assert estimate.rate == 0.0
    assert estimate.upper_95 == pytest.approx(0.020589, abs=1e-6)
    assert estimate.rule_of_three == pytest.approx(3 / 144)
    assert metrics.rate_estimate(1, 10).rule_of_three is None
    assert metrics.rate_estimate(0, 0).rate is None


def test_wilson_interval_known_value() -> None:
    low, high = metrics.wilson_interval(5, 10)
    assert low == pytest.approx(0.236593, abs=1e-5)
    assert high == pytest.approx(0.763407, abs=1e-5)


def test_expected_calibration_error() -> None:
    assert metrics.expected_calibration_error([1.0, 1.0], [True, True]) == pytest.approx(0.0)
    assert metrics.expected_calibration_error([0.9, 0.9], [True, False]) == pytest.approx(0.4)


def test_bootstrap_is_deterministic_and_brackets_the_mean() -> None:
    items = [True] * 90 + [False] * 10

    def mean(sample: list[bool]) -> float:
        return sum(sample) / len(sample)

    first = metrics.bootstrap_ci(items, mean, seed=3)
    assert first == metrics.bootstrap_ci(items, mean, seed=3)
    assert first is not None
    assert first[0] < 0.9 < first[1]
    assert metrics.bootstrap_ci([], mean) is None


def test_confusion_matrix_counts_and_keeps_label_order() -> None:
    table = metrics.confusion_matrix(["a", "a", "b"], ["a", "b", "b"], ["b", "a"])
    assert list(table) == ["b", "a"]
    assert table["a"] == {"b": 1, "a": 1}
    assert table["b"] == {"b": 1, "a": 0}


def test_binomial_cdf_edges() -> None:
    assert metrics.binomial_cdf(-1, 5, 0.5) == 0.0
    assert metrics.binomial_cdf(5, 5, 0.3) == pytest.approx(1.0)
    assert metrics.binomial_cdf(0, 4, 0.5) == pytest.approx(1 / 16)
    assert not math.isnan(metrics.binomial_cdf(100, 1000, 0.1))
