"""Synthetic price book: standard-retail and wholesale lists, slabs, MOQs, overrides, secret costs.

The price stack follows the research notes: price to retailer (PTR) sits below MRP by a category
retailer margin; the distributor's secret landed cost sits 6.5-10% below the standard case
price. Every sell price (list, slab, override) keeps its whole agent band above the floor
``landed * (1 + min_margin)``, so a correct engine can never be forced below cost.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from thokdesk.data.customers import STANDARD_LIST, WHOLESALE_LIST
from thokdesk.data.spec import CategorySpec, SkuSpec
from thokdesk.domain import (
    CustomerPriceOverride,
    MinimumOrderQty,
    PriceBook,
    PriceList,
    PriceListEntry,
    PricingPolicy,
    QuantitySlab,
    SkuCost,
    UnitKind,
)

CASE_DISCOUNT_BP = 50  # a full case is slightly cheaper per piece than loose pieces
WHOLESALE_DISCOUNT_BP = 150
STANDARD_SLABS_BP = ((10, 75), (50, 125), (100, 200))  # (min cases, discount bp)
WHOLESALE_SLABS_BP = ((50, 75), (100, 125))
OVERRIDE_DISCOUNT_BP = 100
FLOOR_HEADROOM_BP = 30  # extra gap kept between the agent-band edge and the floor
SLAB_SHARE = 0.65  # share of SKUs that carry quantity slabs


@dataclass(frozen=True)
class DemoPricing:
    """Hand-set prices for the research worked example (₹130 list, ₹116 ask)."""

    case_paise: int
    slabs: tuple[tuple[int, int], ...]  # (min cases, price paise)
    landed_case_paise: int
    min_margin_bp: int
    moq_cases: int


DEMO_PRICING = {
    "BIS-MONACO-12": DemoPricing(13000, ((10, 12850), (50, 12750), (100, 12650)), 12200, 200, 5),
}

# (customer_id, sku_id, valid_until). One override is already expired on purpose.
OVERRIDES: tuple[tuple[str, str, date], ...] = (
    ("C001", "DET-SURFEXCEL-EW-1KG", date(2027, 1, 31)),
    ("C001", "OIL-FORTUNE-SOY-1L", date(2027, 1, 31)),
    ("C005", "TEA-TATA-PREMIUM-500", date(2027, 1, 15)),
    ("C006", "BEV-COKE-750", date(2027, 1, 31)),
    ("C008", "DET-TIDE-PLUS-1KG", date(2026, 11, 30)),
    ("C012", "BIS-MONACO-12", date(2027, 1, 31)),
    ("C019", "SNK-HALDIRAM-BHUJIA-1KG", date(2027, 2, 28)),
    ("C025", "STP-AASHIRVAAD-ATTA-10KG", date(2027, 2, 28)),
)
OVERRIDE_LISTS = {"C025": WHOLESALE_LIST}


def round_to(value: float, step: int) -> int:
    """Round ``value`` (paise) half-up to a multiple of ``step`` paise."""
    return int(value / step + 0.5) * step


def discount(price: int, bp: int, step: int = 50) -> int:
    """``price`` less ``bp`` basis points, rounded to ``step`` paise."""
    return round_to(price * (10_000 - bp) / 10_000, step)


@dataclass
class _SkuPrices:
    """Working prices for one SKU while the book is assembled."""

    case: int
    piece: int
    slabs: list[tuple[int, int]]
    wholesale_case: int
    wholesale_piece: int
    wholesale_slabs: list[tuple[int, int]]
    landed_case: int
    landed_piece: int
    min_margin_bp: int

    def lowest_case_price(self) -> int:
        """The cheapest case price any customer can get without negotiation."""
        prices = [self.case, self.wholesale_case]
        prices += [p for _, p in self.slabs] + [p for _, p in self.wholesale_slabs]
        return min(prices)


def _slabs(case_price: int, steps: tuple[tuple[int, int], ...]) -> list[tuple[int, int]]:
    slabs: list[tuple[int, int]] = []
    previous = case_price
    for min_qty, bp in steps:
        price = discount(case_price, bp)
        if price < previous:
            slabs.append((min_qty, price))
            previous = price
    return slabs


def _floor_safe_landed(landed: int, lowest_price: int, min_margin_bp: int, agent_bp: int) -> int:
    """Clamp ``landed`` so the floor stays below every price's agent-band edge."""
    edge = lowest_price * (10_000 - agent_bp - FLOOR_HEADROOM_BP) / 10_000
    max_landed = int(edge * 10_000 / (10_000 + min_margin_bp))
    return min(landed, max_landed)


def _sku_prices(
    category: CategorySpec, spec: SkuSpec, rng: random.Random, agent_bp: int
) -> _SkuPrices:
    mrp, n = spec.mrp_paise, spec.case
    retailer_bp = category.retailer_margin_bp + rng.randint(-150, 150)
    distributor_bp = max(650, category.distributor_margin_bp + rng.randint(-100, 150))
    min_margin_bp = rng.choice((150, 200))
    with_slabs = rng.random() < SLAB_SHARE
    demo = DEMO_PRICING.get(spec.sku_id)

    piece = min(mrp, mrp * (10_000 - retailer_bp) // 10_000)
    if demo:
        case, slabs = demo.case_paise, list(demo.slabs)
        min_margin_bp = demo.min_margin_bp
    else:
        case = min(n * mrp, discount(piece * n, CASE_DISCOUNT_BP))
        slabs = _slabs(case, STANDARD_SLABS_BP) if with_slabs else []
    wholesale_case = discount(case, WHOLESALE_DISCOUNT_BP)
    wholesale_piece = piece * (10_000 - WHOLESALE_DISCOUNT_BP) // 10_000
    wholesale_slabs = _slabs(wholesale_case, WHOLESALE_SLABS_BP) if (with_slabs or demo) else []

    prices = _SkuPrices(
        case, piece, slabs, wholesale_case, wholesale_piece, wholesale_slabs, 0, 0, min_margin_bp
    )
    landed_case = demo.landed_case_paise if demo else case * (10_000 - distributor_bp) // 10_000
    prices.landed_case = _floor_safe_landed(
        landed_case, prices.lowest_case_price(), min_margin_bp, agent_bp
    )
    landed_piece = piece * (10_000 - distributor_bp) // 10_000
    prices.landed_piece = _floor_safe_landed(landed_piece, wholesale_piece, min_margin_bp, agent_bp)
    return prices


def _entries(sku_id: str, case: int, piece: int) -> list[PriceListEntry]:
    return [
        PriceListEntry(sku_id=sku_id, unit=UnitKind.CASE, price_paise=case),
        PriceListEntry(sku_id=sku_id, unit=UnitKind.PIECE, price_paise=piece),
    ]


def _slab_models(sku_id: str, slabs: list[tuple[int, int]]) -> list[QuantitySlab]:
    return [
        QuantitySlab(sku_id=sku_id, unit=UnitKind.CASE, min_qty=q, price_paise=p) for q, p in slabs
    ]


def _moq(category: CategorySpec, spec: SkuSpec) -> MinimumOrderQty | None:
    demo = DEMO_PRICING.get(spec.sku_id)
    if demo:
        cases = demo.moq_cases
    elif category.key == "cold_drinks_juices" or (
        category.key == "biscuits" and spec.mrp_paise <= 1000
    ):
        cases = 2
    else:
        return None
    return MinimumOrderQty(sku_id=spec.sku_id, unit=UnitKind.CASE, min_qty=cases)


def build_price_book(specs: list[tuple[CategorySpec, SkuSpec]], rng: random.Random) -> PriceBook:
    """Assemble the full price book for ``specs``. Deterministic for a given ``rng`` state."""
    policy = PricingPolicy()
    standard: list[PriceListEntry] = []
    wholesale: list[PriceListEntry] = []
    std_slabs: list[QuantitySlab] = []
    wh_slabs: list[QuantitySlab] = []
    costs: list[SkuCost] = []
    moqs: list[MinimumOrderQty] = []
    by_sku: dict[str, _SkuPrices] = {}

    for category, spec in specs:
        prices = _sku_prices(category, spec, rng, policy.agent_band_bp)
        by_sku[spec.sku_id] = prices
        standard += _entries(spec.sku_id, prices.case, prices.piece)
        wholesale += _entries(spec.sku_id, prices.wholesale_case, prices.wholesale_piece)
        std_slabs += _slab_models(spec.sku_id, prices.slabs)
        wh_slabs += _slab_models(spec.sku_id, prices.wholesale_slabs)
        costs += [
            SkuCost(
                sku_id=spec.sku_id,
                unit=UnitKind.CASE,
                landed_cost_paise=prices.landed_case,
                min_margin_bp=prices.min_margin_bp,
            ),
            SkuCost(
                sku_id=spec.sku_id,
                unit=UnitKind.PIECE,
                landed_cost_paise=prices.landed_piece,
                min_margin_bp=prices.min_margin_bp,
            ),
        ]
        moq = _moq(category, spec)
        if moq:
            moqs.append(moq)

    overrides = []
    for customer_id, sku_id, valid_until in OVERRIDES:
        prices = by_sku[sku_id]
        wholesale_customer = OVERRIDE_LISTS.get(customer_id) == WHOLESALE_LIST
        base = prices.wholesale_case if wholesale_customer else prices.case
        overrides.append(
            CustomerPriceOverride(
                customer_id=customer_id,
                sku_id=sku_id,
                unit=UnitKind.CASE,
                price_paise=discount(base, OVERRIDE_DISCOUNT_BP),
                valid_until=valid_until,
            )
        )

    return PriceBook(
        price_lists=[
            PriceList(
                price_list_id=STANDARD_LIST,
                name="Standard retail",
                entries=standard,
                slabs=std_slabs,
            ),
            PriceList(
                price_list_id=WHOLESALE_LIST, name="Wholesale", entries=wholesale, slabs=wh_slabs
            ),
        ],
        overrides=overrides,
        moqs=moqs,
        costs=costs,
        policy=policy,
    )
