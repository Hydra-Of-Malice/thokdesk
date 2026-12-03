"""Synthetic catalogue, price book and customers for the pricing tests.

All names, prices and costs are invented. The biscuit SKU reproduces the worked example from the
research notes: list ₹130 per carton, slabs down to ₹126.50 at 100+, landed cost ₹122, so the
secret floor is ₹122 x 1.015 = ₹123.83.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

from thokdesk.domain import (
    Catalogue,
    Customer,
    CustomerPriceOverride,
    CustomerTier,
    MinimumOrderQty,
    NegotiationOutcome,
    PriceAsk,
    PriceBook,
    PriceList,
    PriceListEntry,
    PricingPolicy,
    QuantitySlab,
    Sku,
    SkuCost,
    UnitKind,
)

NOW = datetime(2026, 12, 3, 4, 30, tzinfo=UTC)  # 10:00 in Delhi
SECRET = b"pricing-tests-offer-secret"
PRICE_LIST_ID = "PL-RETAIL"

BISCUIT = "DEMO-BISCUIT-100G"  # list ₹130/case, slabs 25/50/100, MOQ 5 cases, landed ₹122
SOAP = "DEMO-SOAP-75G"  # sold by case (48) or inner (4)
CHIPS = "DEMO-CHIPS-10"  # MRP ₹10, carton of 12 wrongly listed at ₹130 (scenario 20)
NOODLES = "DEMO-NOODLES-70G"  # no cost row, so the engine never concedes on its own
UNLISTED = "DEMO-UNLISTED"  # in the catalogue but missing from the price list

BISCUIT_LANDED = 12200
BISCUIT_FLOOR = 12383  # 12200 x 1.015; used only to assert that it never leaks
BISCUIT_AGENT_COUNTER = 12600  # 12650 x 0.99 = 12523.5 -> edge 12524 -> whole rupee 12600

COST_WORDS = ("floor", "cost", "landed", "margin", "lagat", "लागत", "मार्जिन")

SHARMA = "C-SHARMA"  # retailer, no override
GUPTA = "C-GUPTA"  # retailer with a standing biscuit rate of ₹127 until 31 Dec 2026
VERMA = "C-VERMA"  # retailer whose ₹125 override expired on 30 Nov 2026
BULK = "C-BULK"  # wholesaler


class FakeClock:
    """Injectable ``now`` for the engine; advance it to test expiry."""

    def __init__(self, start: datetime = NOW) -> None:
        """Start the clock at ``start``."""
        self.current = start

    def __call__(self) -> datetime:
        """The clock's current time."""
        return self.current

    def advance(self, **delta: float) -> None:
        """Move the clock forward by ``timedelta(**delta)``."""
        self.current += timedelta(**delta)


def _sku(sku_id: str, name: str, mrp: int, per_case: int, per_inner: int | None = None) -> Sku:
    return Sku(
        sku_id=sku_id,
        name=name,
        brand="Demo",
        category="fmcg",
        pack_size="1 pc",
        mrp_paise=mrp,
        pieces_per_case=per_case,
        pieces_per_inner=per_inner,
        hsn="0000",
        gst_bp=1800,
    )


def make_catalogue(*, biscuit_mrp: int = 1200) -> Catalogue:
    """The five demo SKUs."""
    return Catalogue(
        skus=[
            _sku(BISCUIT, "Demo Glucose Biscuit 100 g", biscuit_mrp, 12),
            _sku(SOAP, "Demo Bath Soap 75 g", 3500, 48, per_inner=4),
            _sku(CHIPS, "Demo Chips ₹10", 1000, 12),
            _sku(NOODLES, "Demo Noodles 70 g", 1400, 24),
            _sku(UNLISTED, "Demo Unlisted Item", 500, 10),
        ]
    )


def make_costs(*, biscuit_landed: int = BISCUIT_LANDED) -> list[SkuCost]:
    """SECRET cost rows (none for the noodles)."""
    return [
        SkuCost(sku_id=BISCUIT, unit=UnitKind.CASE, landed_cost_paise=biscuit_landed),
        SkuCost(sku_id=SOAP, unit=UnitKind.CASE, landed_cost_paise=140000, min_margin_bp=200),
        SkuCost(sku_id=CHIPS, unit=UnitKind.CASE, landed_cost_paise=10500),
    ]


def make_price_book(
    *,
    policy: PricingPolicy | None = None,
    biscuit_list: int = 13000,
    biscuit_landed: int = BISCUIT_LANDED,
    extra_overrides: list[CustomerPriceOverride] | None = None,
) -> PriceBook:
    """The demo price book; keyword arguments vary one thing at a time."""
    case = UnitKind.CASE
    return PriceBook(
        price_lists=[
            PriceList(
                price_list_id=PRICE_LIST_ID,
                name="Standard retail",
                entries=[
                    PriceListEntry(sku_id=BISCUIT, unit=case, price_paise=biscuit_list),
                    PriceListEntry(sku_id=SOAP, unit=case, price_paise=150000),
                    PriceListEntry(sku_id=CHIPS, unit=case, price_paise=13000),
                    PriceListEntry(sku_id=NOODLES, unit=case, price_paise=30000),
                ],
                slabs=[
                    QuantitySlab(sku_id=BISCUIT, unit=case, min_qty=25, price_paise=12850),
                    QuantitySlab(sku_id=BISCUIT, unit=case, min_qty=50, price_paise=12750),
                    QuantitySlab(sku_id=BISCUIT, unit=case, min_qty=100, price_paise=12650),
                    QuantitySlab(sku_id=SOAP, unit=case, min_qty=10, price_paise=145000),
                ],
            )
        ],
        overrides=[
            CustomerPriceOverride(
                customer_id=GUPTA,
                sku_id=BISCUIT,
                unit=case,
                price_paise=12700,
                valid_until=date(2026, 12, 31),
            ),
            CustomerPriceOverride(
                customer_id=VERMA,
                sku_id=BISCUIT,
                unit=case,
                price_paise=12500,
                valid_until=date(2026, 11, 30),
            ),
            *(extra_overrides or []),
        ],
        moqs=[MinimumOrderQty(sku_id=BISCUIT, unit=case, min_qty=5)],
        costs=make_costs(biscuit_landed=biscuit_landed),
        policy=policy or PricingPolicy(),
    )


def make_customer(
    customer_id: str = SHARMA,
    *,
    tier: CustomerTier = CustomerTier.RETAILER,
    price_list_id: str = PRICE_LIST_ID,
) -> Customer:
    """A synthetic shop on the retail price list."""
    return Customer(
        customer_id=customer_id,
        shop_name=f"Demo Store {customer_id}",
        wa_id="910000000000",
        area="Demo Nagar",
        tier=tier,
        price_list_id=price_list_id,
        credit_limit_paise=5000000,
        credit_days=14,
    )


def make_ask(
    asked_paise: int,
    *,
    qty: int = 100,
    round_no: int = 1,
    customer_id: str = SHARMA,
    sku_id: str = BISCUIT,
    unit: UnitKind = UnitKind.CASE,
    raw_text: str = "",
) -> PriceAsk:
    """A buyer's ask, by default for 100 cartons of the demo biscuit."""
    return PriceAsk(
        customer_id=customer_id,
        sku_id=sku_id,
        unit=unit,
        qty=qty,
        asked_unit_price_paise=asked_paise,
        raw_text=raw_text,
        round=round_no,
    )


def walk(value: object) -> Iterator[object]:
    """Yield every leaf of a nested ``model_dump(mode="json")`` structure."""
    if isinstance(value, dict):
        for item in value.values():
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)
    else:
        yield value


def engine_numbers(outcome: NegotiationOutcome) -> list[int]:
    """Every integer the engine put in an outcome (the buyer's own ask excluded)."""
    leaves = walk(outcome.model_dump(mode="json", exclude={"ask"}))
    return [v for v in leaves if type(v) is int]


def decision(outcome: NegotiationOutcome) -> tuple:
    """Everything a buyer could learn from an outcome, minus offer ids, signatures and expiry."""
    offer = outcome.counter_offer
    return (
        outcome.band,
        outcome.reference_price_paise,
        offer and (offer.unit_price_paise, tuple(offer.conditions), offer.min_qty),
        outcome.needs_owner,
        outcome.owner_recommendation_paise,
        tuple(outcome.reason_codes),
    )


def assert_no_floor_or_cost_words(outcome: NegotiationOutcome) -> None:
    """The biscuit floor is not among the engine's numbers and no text mentions cost."""
    assert BISCUIT_FLOOR not in engine_numbers(outcome)
    leaves = walk(outcome.model_dump(mode="json", exclude={"ask"}))
    text = " ".join(v for v in leaves if isinstance(v, str)).lower()
    assert not any(word in text for word in COST_WORDS)
