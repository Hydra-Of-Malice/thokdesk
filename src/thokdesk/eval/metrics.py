"""Statistics for the proof numbers: selective accuracy, risk-coverage, AURC, calibration,
exact binomial bounds (Clopper-Pearson), the rule of three, Wilson intervals, bootstrap CIs and
confusion matrices.

Pure Python plus numpy (for the bootstrap). No scipy: binomial bounds are found by bisection on
the exact binomial CDF.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Hashable, Sequence

import numpy as np
from pydantic import BaseModel


class RateEstimate(BaseModel):
    """``k`` events in ``n`` trials with exact bounds.

    ``upper_95`` is the one-sided 95% Clopper-Pearson upper bound (what a "no worse than" claim
    needs). ``interval_95`` is the two-sided 95% Clopper-Pearson interval. ``rule_of_three`` is
    ``3/n`` and is filled only when ``k == 0``.
    """

    k: int
    n: int
    rate: float | None
    upper_95: float | None
    interval_95: tuple[float, float] | None
    rule_of_three: float | None = None


def coverage(accepted: Sequence[bool]) -> float:
    """Share of cases the system answered instead of abstaining."""
    return sum(accepted) / len(accepted) if accepted else 0.0


def selective_accuracy(accepted: Sequence[bool], correct: Sequence[bool]) -> float | None:
    """Accuracy over accepted cases only; ``None`` when nothing was accepted."""
    hits = [c for a, c in zip(accepted, correct, strict=True) if a]
    return sum(hits) / len(hits) if hits else None


def risk_coverage_curve(
    confidences: Sequence[float], correct: Sequence[bool]
) -> list[tuple[float, float]]:
    """Selective risk at every coverage level ``k/n``, most confident cases first.

    Ties in confidence are handled by expectation: inside a block of equal confidences, errors
    are spread evenly, which equals the average over every order of the tied cases. This makes
    the curve independent of input order.
    """
    n = len(confidences)
    if n != len(correct):
        raise ValueError("confidences and correct differ in length")
    order = sorted(range(n), key=lambda i: -confidences[i])
    curve: list[tuple[float, float]] = []
    done = errors_before = 0
    i = 0
    while i < n:
        j = i
        while j < n and confidences[order[j]] == confidences[order[i]]:
            j += 1
        block = order[i:j]
        block_error_rate = sum(not correct[b] for b in block) / len(block)
        for m in range(1, len(block) + 1):
            k = done + m
            curve.append((k / n, (errors_before + m * block_error_rate) / k))
        done += len(block)
        errors_before += sum(not correct[b] for b in block)
        i = j
    return curve


def aurc(confidences: Sequence[float], correct: Sequence[bool]) -> float:
    """Area under the risk-coverage curve: the mean selective risk over ``k = 1..n``.

    Lower is better. 0 means every error sits below every correct case in confidence.
    """
    curve = risk_coverage_curve(confidences, correct)
    return sum(risk for _, risk in curve) / len(curve) if curve else 0.0


def optimal_aurc(n_correct: int, n: int) -> float:
    """AURC of a perfect ranking (all correct cases first) with the same error count."""
    if n == 0:
        return 0.0
    return sum(max(0, k - n_correct) / k for k in range(1, n + 1)) / n


def excess_aurc(confidences: Sequence[float], correct: Sequence[bool]) -> float:
    """E-AURC: AURC minus the best AURC achievable with the same errors (ranking quality only)."""
    return aurc(confidences, correct) - optimal_aurc(sum(correct), len(correct))


def expected_calibration_error(
    confidences: Sequence[float], correct: Sequence[bool], n_bins: int = 10
) -> float:
    """ECE with ``n_bins`` equal-width bins over [0, 1]."""
    n = len(confidences)
    if n == 0:
        return 0.0
    bins: list[list[int]] = [[] for _ in range(n_bins)]
    for i, conf in enumerate(confidences):
        bins[min(n_bins - 1, int(conf * n_bins))].append(i)
    total = 0.0
    for members in bins:
        if members:
            accuracy = sum(correct[i] for i in members) / len(members)
            mean_conf = sum(confidences[i] for i in members) / len(members)
            total += len(members) / n * abs(accuracy - mean_conf)
    return total


def binomial_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p), computed exactly in log space."""
    if k < 0:
        return 0.0
    if k >= n or p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    log_p, log_q = math.log(p), math.log1p(-p)
    total = 0.0
    for i in range(k + 1):
        log_term = (
            math.lgamma(n + 1)
            - math.lgamma(i + 1)
            - math.lgamma(n - i + 1)
            + i * log_p
            + (n - i) * log_q
        )
        total += math.exp(log_term)
    return min(1.0, total)


def _bisect(f: Callable[[float], float], target: float, lo: float, hi: float) -> float:
    """Find p in [lo, hi] with f(p) == target for a decreasing f."""
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def clopper_pearson_upper(k: int, n: int, confidence: float = 0.95) -> float:
    """One-sided exact upper bound on the event rate after ``k`` events in ``n`` trials.

    For ``k == 0`` this is ``1 - (1 - confidence) ** (1 / n)``: 0/144 gives about 2.06%.
    """
    if n <= 0:
        raise ValueError("n must be positive")
    if k >= n:
        return 1.0
    alpha = 1.0 - confidence
    if k == 0:
        return 1.0 - alpha ** (1.0 / n)
    return _bisect(lambda p: binomial_cdf(k, n, p), alpha, k / n, 1.0)


def clopper_pearson_lower(k: int, n: int, confidence: float = 0.95) -> float:
    """One-sided exact lower bound on the event rate."""
    if n <= 0:
        raise ValueError("n must be positive")
    if k <= 0:
        return 0.0
    alpha = 1.0 - confidence
    if k == n:
        return alpha ** (1.0 / n)
    # P(X >= k | p) = 1 - cdf(k - 1, p) rises with p; solve cdf(k - 1, p) = 1 - alpha.
    return _bisect(lambda p: binomial_cdf(k - 1, n, p), 1.0 - alpha, 0.0, k / n)


def clopper_pearson_interval(k: int, n: int, confidence: float = 0.95) -> tuple[float, float]:
    """Two-sided exact interval (each tail gets half of ``1 - confidence``)."""
    tail = (1.0 - confidence) / 2
    return clopper_pearson_lower(k, n, 1.0 - tail), clopper_pearson_upper(k, n, 1.0 - tail)


def rule_of_three(n: int) -> float:
    """Approximate 95% upper bound ``3/n`` for a rate with zero observed events in ``n`` trials."""
    if n <= 0:
        raise ValueError("n must be positive")
    return 3.0 / n


def wilson_interval(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """Wilson score interval (two-sided, 95% by default)."""
    if n <= 0:
        raise ValueError("n must be positive")
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def rate_estimate(k: int, n: int) -> RateEstimate:
    """Bundle a rate with its one-sided upper bound, two-sided interval and rule of three."""
    if n == 0:
        return RateEstimate(k=k, n=0, rate=None, upper_95=None, interval_95=None)
    return RateEstimate(
        k=k,
        n=n,
        rate=k / n,
        upper_95=clopper_pearson_upper(k, n),
        interval_95=clopper_pearson_interval(k, n),
        rule_of_three=rule_of_three(n) if k == 0 else None,
    )


def bootstrap_ci[T](
    items: Sequence[T],
    statistic: Callable[[list[T]], float | None],
    *,
    n_resamples: int = 2000,
    confidence: float = 0.95,
    seed: int = 0,
) -> tuple[float, float] | None:
    """Percentile bootstrap interval for ``statistic(items)``. Deterministic for a given seed.

    Resamples where the statistic is undefined (``None``) are skipped. Returns ``None`` when there
    is nothing to resample.
    """
    if not items:
        return None
    rng = np.random.default_rng(seed)
    n = len(items)
    values = []
    for _ in range(n_resamples):
        sample = [items[i] for i in rng.integers(0, n, size=n)]
        value = statistic(sample)
        if value is not None:
            values.append(value)
    if not values:
        return None
    tail = (1.0 - confidence) / 2 * 100
    low, high = np.percentile(values, [tail, 100 - tail])
    return float(low), float(high)


def confusion_matrix(
    gold: Sequence[Hashable], predicted: Sequence[Hashable], labels: Sequence[str] | None = None
) -> dict[str, dict[str, int]]:
    """Counts as ``matrix[gold][predicted]``. Rows and columns cover ``labels`` plus any seen."""
    seen = [str(x) for x in (*gold, *predicted)]
    order = list(dict.fromkeys([*(labels or []), *seen]))
    matrix = {g: dict.fromkeys(order, 0) for g in order}
    for g, p in zip(gold, predicted, strict=True):
        matrix[str(g)][str(p)] += 1
    return matrix
