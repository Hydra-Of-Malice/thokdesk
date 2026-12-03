"""Demand forecasting in plain numpy: SES, Croston, SBA and TSB, plus a method chooser.

Each method returns a next-period forecast and its in-sample one-step-ahead forecasts. The error
variance of those one-step forecasts over the last 28 days is the variance estimate used for
safety stock.

Conventions (research notes, section 2; FPP3 section 13.2; StatsForecast):

* SES: level starts at the first observation, ``l = l + alpha * (y - l)``.
* Croston: SES over non-zero sizes and over inter-arrival intervals (first interval = index of
  the first sale + 1), forecast = size / interval. Croston's own alpha was 0.1.
* SBA: Croston x (1 - alpha / 2), which is the 0.95 debiasing factor at alpha = 0.1.
* TSB (Teunter, Syntetos and Babai 2011): SES over the 0/1 "a sale happened" indicator every
  period and over non-zero sizes; forecast = probability x size. Unlike Croston it decays when
  sales stop.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from thokdesk.replenishment.classify import PatternStats, demand_pattern
from thokdesk.replenishment.codes import DemandPattern, ForecastMethod
from thokdesk.replenishment.models import DemandHistory

SES_ALPHA = 0.2
CROSTON_ALPHA = 0.1
TSB_ALPHA_D = 0.1
TSB_ALPHA_P = 0.1
ERROR_WINDOW_DAYS = 28
MIN_ERROR_PERIODS = 4
STOPPED_GAP_FACTOR = 3.0  # trailing zeros >= 3 x the usual gap (ADI) ...
STOPPED_MIN_DAYS = 14  # ... and at least 14 days means "sales have stopped"


@dataclass(frozen=True)
class MethodFit:
    """A method's next-period forecast and its one-step-ahead in-sample forecasts."""

    forecast: float
    fitted: np.ndarray  # fitted[t] uses data before t; nan where the method has no forecast


@dataclass(frozen=True)
class DemandForecast:
    """Forecast for one SKU, converted from periods to days."""

    method: ForecastMethod
    stats: PatternStats
    period_days: int
    mean_per_period: float
    variance_per_period: float
    trailing_zero_periods: int

    @property
    def mean_per_day(self) -> float:
        """Mean demand in pieces per day."""
        return self.mean_per_period / self.period_days

    @property
    def sigma_per_day(self) -> float:
        """Standard deviation of daily demand, assuming independent days."""
        return math.sqrt(self.variance_per_period / self.period_days)

    @property
    def trailing_zero_days(self) -> int:
        """Days since the last sale at the end of the history."""
        return self.trailing_zero_periods * self.period_days


def _as_array(pieces: Sequence[float] | np.ndarray) -> np.ndarray:
    return np.asarray(pieces, dtype=float)


def ses(pieces: Sequence[float], alpha: float = SES_ALPHA) -> MethodFit:
    """Simple exponential smoothing; the level starts at the first observation."""
    y = _as_array(pieces)
    fitted = np.full(y.size, np.nan)
    if y.size == 0:
        return MethodFit(0.0, fitted)
    level = y[0]
    for t in range(1, y.size):
        fitted[t] = level
        level += alpha * (y[t] - level)
    return MethodFit(float(level), fitted)


def croston(pieces: Sequence[float], alpha: float = CROSTON_ALPHA) -> MethodFit:
    """Croston's method: smoothed non-zero size divided by smoothed inter-arrival interval."""
    y = _as_array(pieces)
    fitted = np.full(y.size, np.nan)
    size: float | None = None
    interval = 0.0
    since_last = 1
    for t, value in enumerate(y):
        if size is not None:
            fitted[t] = size / interval
        if value > 0:
            if size is None:
                size, interval = float(value), float(since_last)
            else:
                size += alpha * (value - size)
                interval += alpha * (since_last - interval)
            since_last = 1
        else:
            since_last += 1
    forecast = size / interval if size is not None else 0.0
    return MethodFit(forecast, fitted)


def sba(pieces: Sequence[float], alpha: float = CROSTON_ALPHA) -> MethodFit:
    """Syntetos-Boylan approximation: Croston multiplied by ``1 - alpha / 2``."""
    fit = croston(pieces, alpha)
    factor = 1.0 - alpha / 2.0
    return MethodFit(fit.forecast * factor, fit.fitted * factor)


def tsb(
    pieces: Sequence[float], alpha_d: float = TSB_ALPHA_D, alpha_p: float = TSB_ALPHA_P
) -> MethodFit:
    """Teunter-Syntetos-Babai: smoothed sale probability x smoothed non-zero size."""
    y = _as_array(pieces)
    fitted = np.full(y.size, np.nan)
    probability: float | None = None
    size: float | None = None
    for t, value in enumerate(y):
        if probability is not None and size is not None:
            fitted[t] = probability * size
        occurred = 1.0 if value > 0 else 0.0
        if probability is None:
            probability = occurred
        else:
            probability += alpha_p * (occurred - probability)
        if value > 0:
            size = float(value) if size is None else size + alpha_d * (value - size)
    forecast = (probability or 0.0) * size if size is not None else 0.0
    return MethodFit(forecast, fitted)


def one_step_variance(pieces: Sequence[float], fit: MethodFit, *, window: int) -> float:
    """Mean squared one-step-ahead error over the last ``window`` periods.

    Falls back to the population variance of the series when fewer than two errors exist.
    """
    y = _as_array(pieces)
    mask = ~np.isnan(fit.fitted)
    errors = (y - fit.fitted)[mask][-window:]
    if errors.size >= 2:
        return float(np.mean(errors**2))
    return float(np.var(y)) if y.size else 0.0


def trailing_zeros(pieces: Sequence[float]) -> int:
    """Number of zero periods at the end of the series."""
    y = _as_array(pieces)
    nonzero = np.flatnonzero(y)
    return int(y.size) if nonzero.size == 0 else int(y.size - 1 - nonzero[-1])


def demand_stopped(stats: PatternStats, trailing_zero_periods: int, period_days: int) -> bool:
    """True when the current run without sales is long compared with the usual gap."""
    if stats.pattern is DemandPattern.NO_DEMAND:
        return False
    long_in_days = trailing_zero_periods * period_days >= STOPPED_MIN_DAYS
    return long_in_days and trailing_zero_periods >= STOPPED_GAP_FACTOR * stats.adi


def choose_method(
    stats: PatternStats, trailing_zero_periods: int, period_days: int
) -> ForecastMethod:
    """Pick a method by demand class.

    No demand -> NONE; sales stopped -> TSB (decays); smooth or erratic -> SES;
    intermittent or lumpy -> SBA (Croston without its upward bias).
    """
    if stats.pattern is DemandPattern.NO_DEMAND:
        return ForecastMethod.NONE
    if demand_stopped(stats, trailing_zero_periods, period_days):
        return ForecastMethod.TSB
    if stats.pattern in (DemandPattern.SMOOTH, DemandPattern.ERRATIC):
        return ForecastMethod.SES
    return ForecastMethod.SBA


_FITTERS = {
    ForecastMethod.SES: ses,
    ForecastMethod.CROSTON: croston,
    ForecastMethod.SBA: sba,
    ForecastMethod.TSB: tsb,
}


def forecast_history(
    history: DemandHistory, *, method: ForecastMethod | None = None
) -> DemandForecast:
    """Classify the series, choose (or use the given) method and return mean and variance."""
    stats = demand_pattern(history.pieces)
    zeros = trailing_zeros(history.pieces)
    chosen = method or choose_method(stats, zeros, history.period_days)
    fitter = _FITTERS.get(chosen)
    if fitter is None or not history.pieces:
        return DemandForecast(chosen, stats, history.period_days, 0.0, 0.0, zeros)
    fit = fitter(history.pieces)
    window = max(MIN_ERROR_PERIODS, ERROR_WINDOW_DAYS // history.period_days)
    variance = one_step_variance(history.pieces, fit, window=window)
    return DemandForecast(chosen, stats, history.period_days, fit.forecast, variance, zeros)
