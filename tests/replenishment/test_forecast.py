"""Forecasting methods on small series, with the expected numbers worked out by hand."""

from __future__ import annotations

import math

import numpy as np
import pytest

from tests.replenishment.factories import TODAY, series
from thokdesk.replenishment import (
    DemandHistory,
    DemandPattern,
    ForecastMethod,
    croston,
    forecast_history,
    sba,
    ses,
    tsb,
)
from thokdesk.replenishment.classify import demand_pattern
from thokdesk.replenishment.forecast import (
    MethodFit,
    choose_method,
    one_step_variance,
    trailing_zeros,
)

INTERMITTENT = [0, 3, 0, 0, 6]


def test_ses_level_and_one_step_fits() -> None:
    # level 10 -> 11 -> 9.5 -> 9.75 with alpha 0.5; fitted values are the level before each step
    fit = ses([10, 12, 8, 10], alpha=0.5)
    assert fit.forecast == pytest.approx(9.75)
    assert np.isnan(fit.fitted[0])
    assert fit.fitted[1:].tolist() == pytest.approx([10.0, 11.0, 9.5])


def test_ses_empty_series_is_zero() -> None:
    assert ses([]).forecast == 0.0


def test_croston_by_hand() -> None:
    # sizes 3 then 6, intervals 2 (first sale at index 1) then 3
    # size 3 + 0.1 * (6 - 3) = 3.3; interval 2 + 0.1 * (3 - 2) = 2.1; forecast 3.3 / 2.1
    fit = croston(INTERMITTENT, alpha=0.1)
    assert fit.forecast == pytest.approx(3.3 / 2.1)
    assert np.isnan(fit.fitted[:2]).all()
    assert fit.fitted[2:].tolist() == pytest.approx([1.5, 1.5, 1.5])


def test_sba_is_croston_times_one_minus_half_alpha() -> None:
    assert sba(INTERMITTENT, alpha=0.1).forecast == pytest.approx(0.95 * 3.3 / 2.1)
    assert sba(INTERMITTENT, alpha=0.5).forecast == pytest.approx(0.75 * 1.8)


def test_tsb_by_hand() -> None:
    # probability: 0 -> 0.5 -> 0.25 -> 0.125 -> 0.5625; size: 3 -> 4.5 (alpha 0.5 for both)
    fit = tsb(INTERMITTENT, alpha_d=0.5, alpha_p=0.5)
    assert fit.forecast == pytest.approx(0.5625 * 4.5)
    assert fit.fitted[2:].tolist() == pytest.approx([1.5, 0.75, 0.375])


def test_tsb_decays_when_sales_stop_but_croston_does_not() -> None:
    stopped = [5, 0, 4, 6, 0, 5] + [0] * 30
    assert tsb(stopped).forecast < 0.1 * croston(stopped).forecast
    assert croston(stopped).forecast == pytest.approx(croston(stopped[:6]).forecast)


def test_no_demand_methods_return_zero() -> None:
    for method in (croston, sba, tsb):
        assert method([0, 0, 0]).forecast == 0.0


def test_one_step_variance_uses_recent_errors() -> None:
    fit = ses([10, 12, 8, 10], alpha=0.5)
    # errors 2, -3, 0.5 -> mean square 13.25 / 3
    assert one_step_variance([10, 12, 8, 10], fit, window=28) == pytest.approx(13.25 / 3)
    # window 2 keeps the last two errors: (9 + 0.25) / 2
    assert one_step_variance([10, 12, 8, 10], fit, window=2) == pytest.approx(4.625)


def test_one_step_variance_falls_back_to_series_variance() -> None:
    fit = MethodFit(forecast=2.0, fitted=np.array([np.nan, 1.0]))
    assert one_step_variance([1, 3], fit, window=28) == pytest.approx(1.0)


def test_trailing_zeros() -> None:
    assert trailing_zeros([1, 0, 2, 0, 0]) == 2
    assert trailing_zeros([0, 0]) == 2
    assert trailing_zeros([1]) == 0


@pytest.mark.parametrize(
    ("pieces", "expected"),
    [
        ([5] * 20, ForecastMethod.SES),  # smooth
        ([1, 9] * 10, ForecastMethod.SES),  # erratic
        ([0, 4] * 10, ForecastMethod.SBA),  # intermittent
        ([0, 1, 0, 9] * 5, ForecastMethod.SBA),  # lumpy
        ([0] * 20, ForecastMethod.NONE),  # no demand
        ([3] * 20 + [0] * 14, ForecastMethod.TSB),  # sales stopped 14 days ago
    ],
)
def test_choose_method_by_class(pieces: list[int], expected: ForecastMethod) -> None:
    stats = demand_pattern(pieces)
    assert choose_method(stats, trailing_zeros(pieces), 1) is expected


def test_short_gap_is_not_a_stop() -> None:
    # 13 zero days is under the 14-day minimum, so the intermittent series keeps SBA
    pieces = [3] * 20 + [0] * 13
    assert choose_method(demand_pattern(pieces), trailing_zeros(pieces), 1) is ForecastMethod.SBA


def test_forecast_history_daily() -> None:
    fc = forecast_history(series("X", [24] * 56))
    assert fc.method is ForecastMethod.SES
    assert fc.stats.pattern is DemandPattern.SMOOTH
    assert fc.mean_per_day == pytest.approx(24.0)
    assert fc.sigma_per_day == pytest.approx(0.0)


def test_forecast_history_weekly_converts_to_days() -> None:
    weekly = DemandHistory(sku_id="X", period_days=7, end_on=TODAY, pieces=(70, 84) * 4)
    fc = forecast_history(weekly)
    assert fc.period_days == 7
    assert fc.mean_per_day == pytest.approx(fc.mean_per_period / 7)
    assert fc.sigma_per_day == pytest.approx(math.sqrt(fc.variance_per_period / 7))


def test_forecast_history_respects_explicit_method() -> None:
    fc = forecast_history(series("X", INTERMITTENT), method=ForecastMethod.CROSTON)
    assert fc.method is ForecastMethod.CROSTON
    assert fc.mean_per_period == pytest.approx(3.3 / 2.1)
