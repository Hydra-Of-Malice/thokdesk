"""Per-SKU planning: forecast, uplift, price events and the order-up-to numbers for one line.

The planner only computes numbers. ``rules`` turns them into findings, and ``draft`` decides
whether a line goes into the PO or is held for a person.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from thokdesk.domain import Sku
from thokdesk.replenishment.codes import (
    AbcClass,
    DemandPattern,
    ForecastMethod,
    PriceEventKind,
)
from thokdesk.replenishment.forecast import DemandForecast, forecast_history
from thokdesk.replenishment.models import (
    CompanyAsk,
    DemandHistory,
    DemandUplift,
    ForecastDetail,
    OrderMath,
    PriceEvent,
    ReplenishmentPolicy,
    StockPosition,
    SupplierTerms,
)
from thokdesk.replenishment.policy import (
    ExpiryExposure,
    apply_moq,
    cases_for,
    cover_cap_days,
    cover_days,
    expiry_exposure,
    max_cases_under_cap,
    net_need,
    order_up_to_level,
    z_value,
)

_DECIMALS = 3


@dataclass(frozen=True)
class SkuContext:
    """Everything known about one SKU when a PO is drafted."""

    sku: Sku
    terms: SupplierTerms
    history: DemandHistory | None
    abc: AbcClass
    available_pieces: int
    position: StockPosition
    backorder_pieces: int
    ask: CompanyAsk | None = None

    @property
    def history_days(self) -> int:
        """Days of demand history (0 when there is none)."""
        return self.history.history_days if self.history else 0


@dataclass(frozen=True)
class SkuPlan:
    """The computed numbers for one SKU, before rules route it into the PO or a hold."""

    ctx: SkuContext
    forecast: ForecastDetail
    math: OrderMath
    exposure: ExpiryExposure
    shelf_life_cap: bool  # True when shelf life (not max cover) set the cover cap
    uplift: DemandUplift | None
    hike: PriceEvent | None
    price_drop: PriceEvent | None  # a cut or MRP change inside the event window
    core_cases: int  # demand-justified cases after MOQ, before the cover cap
    prebuy_cases: int  # extra cases a price-hike pre-buy would add, before the cover cap
    prebuy_allowed: bool
    wanted_cases: int  # core cases plus allowed pre-buy cases
    final_cases: int  # after the cover cap; 0 when even the MOQ would break the cap

    @property
    def exceeds_cap(self) -> bool:
        """True when stock is needed but even the minimum order would break the cover cap."""
        return self.wanted_cases > 0 and self.final_cases == 0

    @property
    def capped(self) -> bool:
        """True when the cover cap trimmed the order but kept part of it."""
        return 0 < self.final_cases < self.wanted_cases


def find_uplift(
    uplifts: Iterable[DemandUplift], sku: Sku, start: date, end: date
) -> DemandUplift | None:
    """The largest uplift that names this SKU and overlaps ``[start, end]``."""
    matches = [u for u in uplifts if u.applies_to(sku) and u.overlaps(start, end)]
    return max(matches, key=lambda u: (u.factor, u.label), default=None)


def find_price_event(
    policy: ReplenishmentPolicy, sku: Sku, today: date, kinds: tuple[PriceEventKind, ...]
) -> PriceEvent | None:
    """The earliest event of ``kinds`` for this SKU effective after today, inside the window."""
    window_end = today + timedelta(days=policy.price_event_window_days)
    matches = [
        e
        for e in policy.price_events
        if e.kind in kinds and e.applies_to(sku) and today < e.effective_on <= window_end
    ]
    return min(matches, key=lambda e: (e.effective_on, e.kind), default=None)


def prebuy_allowed(
    terms: SupplierTerms, exposure: ExpiryExposure, policy: ReplenishmentPolicy
) -> bool:
    """Pre-buy only long-shelf-life SKUs that are not expiry-prone (rule R6)."""
    shelf = terms.shelf_life_days
    return not exposure.prone and shelf is not None and shelf >= policy.prebuy_min_shelf_life_days


def _forecast_detail(
    ctx: SkuContext, fc: DemandForecast | None, uplift: DemandUplift | None
) -> ForecastDetail:
    factor = uplift.factor if uplift else 1.0
    if fc is None:
        return ForecastDetail(
            method=ForecastMethod.NONE,
            pattern=DemandPattern.NO_DEMAND,
            history_days=0,
            source=None,
            adi=None,
            cv2=0.0,
            trailing_zero_days=0,
            mean_per_day=0.0,
            sigma_per_day=0.0,
            uplift_label=uplift.label if uplift else None,
            uplift_factor=factor,
            adjusted_mean_per_day=0.0,
            adjusted_sigma_per_day=0.0,
        )
    stats = fc.stats
    return ForecastDetail(
        method=fc.method,
        pattern=stats.pattern,
        history_days=ctx.history_days,
        source=ctx.history.source if ctx.history else None,
        adi=round(stats.adi, _DECIMALS) if stats.nonzero_periods else None,
        cv2=round(stats.cv2, _DECIMALS),
        trailing_zero_days=fc.trailing_zero_days,
        mean_per_day=round(fc.mean_per_day, _DECIMALS),
        sigma_per_day=round(fc.sigma_per_day, _DECIMALS),
        uplift_label=uplift.label if uplift else None,
        uplift_factor=factor,
        adjusted_mean_per_day=round(fc.mean_per_day * factor, _DECIMALS),
        adjusted_sigma_per_day=round(fc.sigma_per_day * factor, _DECIMALS),
    )


def plan_sku(ctx: SkuContext, policy: ReplenishmentPolicy, today: date) -> SkuPlan:
    """Compute forecast, order-up-to level, case rounding, MOQ and cover cap for one SKU."""
    terms = ctx.terms
    horizon = policy.review_period_days + terms.lead_time_days
    fc = forecast_history(ctx.history) if ctx.history and ctx.history.pieces else None
    uplift = find_uplift(policy.uplifts, ctx.sku, today, today + timedelta(days=horizon))
    detail = _forecast_detail(ctx, fc, uplift)
    mean = (fc.mean_per_day if fc else 0.0) * detail.uplift_factor
    sigma = (fc.sigma_per_day if fc else 0.0) * detail.uplift_factor

    service = policy.service_levels[ctx.abc]
    z = z_value(service)
    exposure = expiry_exposure(ctx.sku, terms, ctx.position, policy)
    hike = find_price_event(policy, ctx.sku, today, (PriceEventKind.HIKE,))
    drop = find_price_event(policy, ctx.sku, today, (PriceEventKind.CUT, PriceEventKind.MRP_CHANGE))
    allow_prebuy = hike is not None and prebuy_allowed(terms, exposure, policy)
    prebuy_days = policy.prebuy_extra_days if hike else 0

    base = order_up_to_level(mean, sigma, horizon, z)
    with_prebuy = order_up_to_level(mean, sigma, horizon, z, extra_days=prebuy_days)
    position = ctx.available_pieces + ctx.position.on_order_pieces - ctx.backorder_pieces
    need = net_need(base.level, position)
    need_cases = cases_for(need, terms.case_pack)
    core = apply_moq(need_cases, terms.moq_cases)
    total = apply_moq(
        cases_for(net_need(with_prebuy.level, position), terms.case_pack), terms.moq_cases
    )
    prebuy_cases = total - core
    wanted = core + (prebuy_cases if allow_prebuy else 0)

    cap_days, shelf_cap = cover_cap_days(policy, terms, exposure)
    cap_cases = max_cases_under_cap(mean, cap_days, position, terms.case_pack)
    if wanted <= cap_cases:
        final = wanted
    elif cap_cases >= terms.moq_cases:
        final = cap_cases
    else:
        final = 0

    now = cover_days(position, mean)
    after = cover_days(position + final * terms.case_pack, mean)
    math_detail = OrderMath(
        review_days=policy.review_period_days,
        lead_days=terms.lead_time_days,
        horizon_days=horizon,
        service_level=service,
        z=round(z, _DECIMALS),
        cycle_stock_pieces=round(base.cycle_stock, _DECIMALS),
        safety_stock_pieces=round(base.safety_stock, _DECIMALS),
        order_up_to_pieces=base.level,
        on_hand_pieces=ctx.available_pieces,
        on_order_pieces=ctx.position.on_order_pieces,
        backorder_pieces=ctx.backorder_pieces,
        inventory_position_pieces=position,
        net_need_pieces=need,
        need_cases=need_cases,
        case_pack=terms.case_pack,
        moq_cases=terms.moq_cases,
        prebuy_days=prebuy_days if allow_prebuy else 0,
        prebuy_pieces=round(with_prebuy.extra_stock, _DECIMALS) if allow_prebuy else 0.0,
        cover_cap_days=cap_days,
        cap_cases=cap_cases,
        cover_days_now=round(now, _DECIMALS) if now is not None else None,
        cover_days_after_receipt=round(after, _DECIMALS) if after is not None else None,
    )
    return SkuPlan(
        ctx=ctx,
        forecast=detail,
        math=math_detail,
        exposure=exposure,
        shelf_life_cap=shelf_cap,
        uplift=uplift,
        hike=hike,
        price_drop=drop,
        core_cases=core,
        prebuy_cases=prebuy_cases,
        prebuy_allowed=allow_prebuy,
        wanted_cases=wanted,
        final_cases=final,
    )
