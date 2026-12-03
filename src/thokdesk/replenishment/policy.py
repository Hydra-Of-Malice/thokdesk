"""Order-up-to policy arithmetic: safety stock, case rounding, MOQ, cover caps and cash budget.

Periodic review (R, S) policy from the research notes (section 2, step 4):

* order-up-to ``S = mean x (L + R) + z x sigma x sqrt(L + R)``, with ``z`` from the service level;
* net need ``= S - (on hand + on order - backorders)``;
* round up to whole supplier cases, then lift to the company MOQ;
* cap cover after receipt at ``max_cover_days`` (or a shelf-life cap for expiry-prone SKUs);
* allocate a cash budget greedily: A before B before C, need before pre-buy, lowest cover first.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import NormalDist

from thokdesk.domain import Sku
from thokdesk.replenishment.codes import AbcClass
from thokdesk.replenishment.models import ReplenishmentPolicy, StockPosition, SupplierTerms

_ABC_RANK = {AbcClass.A: 0, AbcClass.B: 1, AbcClass.C: 2}


@dataclass(frozen=True)
class OrderUpTo:
    """The parts of an order-up-to level, in pieces."""

    cycle_stock: float
    safety_stock: float
    extra_stock: float  # pre-buy pieces, 0 when there is no price-hike pre-buy
    level: int  # ceil(cycle + safety + extra)


@dataclass(frozen=True)
class ExpiryExposure:
    """Why a SKU counts as expiry-prone (research notes, rule R4)."""

    category: bool
    short_shelf_life: bool
    returns_pieces: int
    near_expiry_pieces: int

    @property
    def prone(self) -> bool:
        """True when any expiry signal is present."""
        return (
            self.category
            or self.short_shelf_life
            or self.returns_pieces > 0
            or self.near_expiry_pieces > 0
        )


@dataclass(frozen=True)
class BudgetItem:
    """One candidate PO line for cash-budget allocation."""

    sku_id: str
    abc: AbcClass
    cover_days_now: float | None  # None means no measurable demand (lowest priority)
    core_cases: int  # demand-justified cases
    extra_cases: int  # discretionary cases (price-hike pre-buy), funded last
    moq_cases: int
    price_per_case_paise: int


def _ceil(value: float) -> int:
    """Ceiling that ignores floating-point noise below one millionth."""
    return math.ceil(round(value, 6))


def z_value(service_level: float) -> float:
    """Standard-normal quantile for a cycle service level, e.g. 0.95 -> 1.645."""
    return NormalDist().inv_cdf(service_level)


def order_up_to_level(
    mean_per_day: float,
    sigma_per_day: float,
    horizon_days: int,
    z: float,
    *,
    extra_days: int = 0,
) -> OrderUpTo:
    """``S = mean x H + z x sigma x sqrt(H) + mean x extra_days`` with ``H = lead + review``."""
    cycle = mean_per_day * horizon_days
    safety = z * sigma_per_day * math.sqrt(horizon_days)
    extra = mean_per_day * extra_days
    return OrderUpTo(cycle, safety, extra, _ceil(cycle + safety + extra))


def net_need(order_up_to: int, inventory_position: int) -> int:
    """Pieces needed to bring the inventory position up to the order-up-to level."""
    return max(0, order_up_to - inventory_position)


def cases_for(pieces: int, case_pack: int) -> int:
    """Round a piece count up to whole cases."""
    return -(-pieces // case_pack) if pieces > 0 else 0


def apply_moq(cases: int, moq_cases: int) -> int:
    """Lift a positive order to the supplier's minimum; zero stays zero."""
    return max(cases, moq_cases) if cases > 0 else 0


def cover_days(pieces: int, mean_per_day: float) -> float | None:
    """Days ``pieces`` last at ``mean_per_day``; ``None`` when there is no demand."""
    return pieces / mean_per_day if mean_per_day > 0 else None


def expiry_exposure(
    sku: Sku, terms: SupplierTerms, position: StockPosition, policy: ReplenishmentPolicy
) -> ExpiryExposure:
    """Collect the expiry signals for one SKU."""
    shelf = terms.shelf_life_days
    return ExpiryExposure(
        category=sku.category in policy.expiry_prone_categories,
        short_shelf_life=shelf is not None and shelf <= policy.short_shelf_life_days,
        returns_pieces=position.expiry_returns_90d_pieces,
        near_expiry_pieces=position.near_expiry_pieces,
    )


def cover_cap_days(
    policy: ReplenishmentPolicy, terms: SupplierTerms, exposure: ExpiryExposure
) -> tuple[int, bool]:
    """Most days of cover allowed after receipt, and whether shelf life set the cap.

    Expiry-prone SKUs with a known shelf life are capped at ``shelf life x fraction`` when that
    is lower than ``max_cover_days`` (rule R3).
    """
    cap = policy.max_cover_days
    if exposure.prone and terms.shelf_life_days is not None:
        shelf_cap = math.floor(terms.shelf_life_days * policy.shelf_life_cover_fraction)
        if shelf_cap < cap:
            return shelf_cap, True
    return cap, False


def max_cases_under_cap(
    mean_per_day: float, cap_days: int, inventory_position: int, case_pack: int
) -> int:
    """Most whole cases that keep cover after receipt at or below ``cap_days``."""
    room = mean_per_day * cap_days - inventory_position
    return max(0, math.floor(round(room, 6) / case_pack))


def _priority(chunk: tuple[BudgetItem, bool]) -> tuple[int, bool, float, str]:
    item, is_extra = chunk
    cover = item.cover_days_now if item.cover_days_now is not None else math.inf
    return _ABC_RANK[item.abc], is_extra, cover, item.sku_id


def allocate_budget(items: Sequence[BudgetItem], budget_paise: int | None) -> dict[str, int]:
    """Greedy allocation of cases under a cash budget (rule R2: trim C, then B).

    Chunks are funded in order: class (A, B, C), then a line's demand-justified cases before its
    pre-buy cases, then lowest current cover, then SKU id. Pre-buy cases are funded only when
    the line's core cases were. A line that cannot reach its MOQ gets nothing. Without a budget
    every case is funded.
    """
    if budget_paise is None:
        return {item.sku_id: item.core_cases + item.extra_cases for item in items}
    chunks = [(item, False) for item in items] + [
        (item, True) for item in items if item.extra_cases
    ]
    allowed = {item.sku_id: 0 for item in items}
    remaining = budget_paise
    for item, is_extra in sorted(chunks, key=_priority):
        if is_extra and allowed[item.sku_id] < item.core_cases:
            continue
        wanted = item.extra_cases if is_extra else item.core_cases
        take = min(wanted, remaining // item.price_per_case_paise)
        if allowed[item.sku_id] + take < item.moq_cases:
            take = 0
        allowed[item.sku_id] += take
        remaining -= take * item.price_per_case_paise
    return allowed
