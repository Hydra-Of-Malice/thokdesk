"""Synthetic test data for the replenishment tests. Every name and number here is made up."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from thokdesk.domain import (
    Catalogue,
    Order,
    OrderLine,
    OrderLineDraft,
    PriceBook,
    Sku,
    StockLevel,
    World,
)
from thokdesk.domain.enums import InputKind, Language, LineStatus, OrderStatus
from thokdesk.replenishment import (
    AbcClass,
    CompanyAsk,
    DemandHistory,
    DemandUplift,
    DraftPurchaseOrder,
    PriceEvent,
    PriceEventKind,
    ReplenishmentPolicy,
    StockPosition,
    SupplierTerms,
    draft_purchase_order,
)
from thokdesk.replenishment.planner import SkuContext, SkuPlan, plan_sku

TODAY = date(2026, 12, 18)
SUPPLIER = "SS-DEL-01"


def make_sku(sku_id: str, name: str, category: str, case: int, *, active: bool = True) -> Sku:
    """A synthetic catalogue SKU."""
    return Sku(
        sku_id=sku_id,
        name=name,
        brand="Synthetic",
        category=category,
        pack_size="1 pc",
        mrp_paise=1000,
        pieces_per_case=case,
        hsn="0000",
        gst_bp=1800,
        active=active,
    )


def make_terms(
    sku_id: str,
    case_pack: int,
    price_per_case_paise: int,
    *,
    lead: int = 2,
    moq: int = 1,
    shelf: int | None = 365,
    new: bool = False,
    discontinued: bool = False,
) -> SupplierTerms:
    """Synthetic supplier terms for one SKU."""
    return SupplierTerms(
        sku_id=sku_id,
        supplier_id=SUPPLIER,
        lead_time_days=lead,
        case_pack=case_pack,
        moq_cases=moq,
        price_per_case_paise=price_per_case_paise,
        shelf_life_days=shelf,
        new_launch=new,
        discontinued=discontinued,
    )


def daily(sku_id: str, week: Sequence[int], weeks: int = 8) -> DemandHistory:
    """A daily series that repeats ``week`` for ``weeks`` weeks, ending yesterday."""
    return DemandHistory(
        sku_id=sku_id, end_on=TODAY - timedelta(days=1), pieces=tuple(week) * weeks
    )


def series(sku_id: str, pieces: Sequence[int]) -> DemandHistory:
    """A daily series from explicit values, ending yesterday."""
    return DemandHistory(sku_id=sku_id, end_on=TODAY - timedelta(days=1), pieces=tuple(pieces))


def make_world(skus: Sequence[Sku], stock: dict[str, tuple[int, int]]) -> World:
    """A world with the given SKUs and ``{sku_id: (on_hand, reserved)}`` stock."""
    return World(
        distributor_name="Synthetic Traders",
        today=TODAY,
        catalogue=Catalogue(skus=list(skus)),
        customers=[],
        price_book=PriceBook(price_lists=[]),
        stock=[
            StockLevel(sku_id=k, on_hand_pieces=on_hand, reserved_pieces=reserved)
            for k, (on_hand, reserved) in stock.items()
        ],
    )


def make_order(
    order_id: str,
    lines: Sequence[tuple[str, int, int | None, LineStatus]],
    *,
    status: OrderStatus = OrderStatus.AWAITING_OWNER_APPROVAL,
    created: date = TODAY,
) -> Order:
    """An order with ``(sku_id, qty_pieces, filled_pieces, line_status)`` lines."""
    at = datetime(created.year, created.month, created.day, 10, 0)
    return Order(
        order_id=order_id,
        customer_id="C-001",
        input_kind=InputKind.TEXT,
        language=Language.HINGLISH,
        status=status,
        lines=[
            OrderLine(
                line_no=i + 1,
                draft=OrderLineDraft(raw_text=sku_id, product_text=sku_id),
                sku_id=sku_id,
                qty_pieces=qty,
                filled_pieces=filled,
                status=line_status,
            )
            for i, (sku_id, qty, filled, line_status) in enumerate(lines)
        ],
        created_at=at,
        updated_at=at,
    )


def plan_for(
    terms: SupplierTerms,
    history: DemandHistory | None,
    *,
    policy: ReplenishmentPolicy | None = None,
    available: int = 0,
    position: StockPosition | None = None,
    backorder: int = 0,
    ask: CompanyAsk | None = None,
    sku: Sku | None = None,
) -> SkuPlan:
    """Plan one SKU directly, without drafting a whole PO."""
    ctx = SkuContext(
        sku=sku or make_sku(terms.sku_id, f"Item {terms.sku_id}", "general", terms.case_pack),
        terms=terms,
        history=history,
        abc=AbcClass.B,
        available_pieces=available,
        position=position or StockPosition(sku_id=terms.sku_id),
        backorder_pieces=backorder,
        ask=ask,
    )
    return plan_sku(ctx, policy or ReplenishmentPolicy(), TODAY)


def one_sku_draft(
    terms: SupplierTerms,
    history: DemandHistory | None,
    *,
    policy: ReplenishmentPolicy | None = None,
    stock: tuple[int, int] = (0, 0),
    sku: Sku | None = None,
    **kwargs: Any,
) -> DraftPurchaseOrder:
    """Draft a PO for a single SKU; extra keyword arguments go to ``draft_purchase_order``."""
    sku = sku or make_sku(terms.sku_id, f"Item {terms.sku_id}", "general", terms.case_pack)
    world = make_world([sku], {terms.sku_id: stock})
    demand = {terms.sku_id: history} if history else {}
    return draft_purchase_order(
        world, demand, {terms.sku_id: terms}, policy or ReplenishmentPolicy(), **kwargs
    )


# --------------------------------------------------------------------------- the 5-SKU demo

NOODLES, DETERGENT, CHOCOLATE, BISCUIT, DISHBAR = (
    "NOODLE-70G",
    "DETERGENT-1KG",
    "CHOCO-GIFT-118G",
    "BISCUIT-CREAM-75G",
    "DISHBAR-155G",
)


def demo_skus() -> list[Sku]:
    """Five synthetic SKUs for the end-to-end demo."""
    return [
        make_sku(NOODLES, "Instant Noodles 70 g", "noodles", 96),
        make_sku(DETERGENT, "Detergent Powder 1 kg", "detergent", 24),
        make_sku(CHOCOLATE, "Chocolate Gift Pack 118 g", "chocolates", 24),
        make_sku(BISCUIT, "Cream Biscuit 75 g", "biscuits", 72),
        make_sku(DISHBAR, "Dishwash Bar 155 g", "dishwash", 60),
    ]


def demo_terms() -> dict[str, SupplierTerms]:
    """Supplier terms for the demo (synthetic rates, lead time 2 days)."""
    terms = [
        make_terms(NOODLES, 96, 115_200, shelf=270),
        make_terms(DETERGENT, 24, 264_000, shelf=730),
        make_terms(CHOCOLATE, 24, 288_000, shelf=270),
        make_terms(BISCUIT, 72, 64_800, shelf=120),
        make_terms(DISHBAR, 60, 54_000, shelf=540),
    ]
    return {t.sku_id: t for t in terms}


def demo_demand() -> dict[str, DemandHistory]:
    """Eight weeks of daily demand with a weekly shape (Sunday low)."""
    return {
        NOODLES: daily(NOODLES, [80, 96, 72, 88, 104, 120, 48]),
        DETERGENT: daily(DETERGENT, [10, 12, 8, 11, 14, 15, 6]),
        CHOCOLATE: daily(CHOCOLATE, [4, 5, 3, 4, 6, 8, 2]),
        BISCUIT: daily(BISCUIT, [28, 32, 26, 30, 34, 38, 22]),
        DISHBAR: daily(DISHBAR, [7, 9, 6, 8, 10, 11, 5]),
    }


def demo_world() -> World:
    """Noodle stock is fully reserved after the part-fill; the rest have some stock."""
    stock = {
        NOODLES: (40, 40),
        DETERGENT: (60, 0),
        CHOCOLATE: (10, 0),
        BISCUIT: (60, 0),
        DISHBAR: (10, 0),
    }
    return make_world(demo_skus(), stock)


def demo_trigger_order() -> Order:
    """A shop asked for 2 cases of noodles; only 40 pieces could be filled."""
    return make_order("ORD-0042", [(NOODLES, 192, 40, LineStatus.PART_FILLED)])


def demo_policy(*, budget_paise: int | None = None) -> ReplenishmentPolicy:
    """Christmas uplift on chocolates and an 8% detergent price hike on 22 Dec."""
    return ReplenishmentPolicy(
        cash_budget_paise=budget_paise,
        expiry_prone_categories=("biscuits",),
        price_events=(
            PriceEvent(
                kind=PriceEventKind.HIKE,
                effective_on=date(2026, 12, 22),
                change_bp=800,
                categories=("detergent",),
                source="company circular",
            ),
        ),
        uplifts=(
            DemandUplift(
                label="Christmas-New Year",
                factor=1.4,
                starts_on=date(2026, 12, 20),
                ends_on=date(2027, 1, 1),
                categories=("chocolates",),
            ),
        ),
    )


def demo_positions() -> dict[str, StockPosition]:
    """Biscuits: expiry returns in the last 90 days and some stock near expiry."""
    return {
        BISCUIT: StockPosition(sku_id=BISCUIT, near_expiry_pieces=24, expiry_returns_90d_pieces=36)
    }


def demo_asks() -> list[CompanyAsk]:
    """A month-end scheme push from the company salesman."""
    return [CompanyAsk(sku_id=BISCUIT, cases=20, source="company salesman", mentions_target=True)]
