"""Synthetic activity: warehouse stock, invoices (the credit ledger) and purchase histories.

Stock has a handful of deliberately low and out-of-stock SKUs. Invoices tell one ledger story per
customer (see ``CreditState``): clean shops have nothing overdue, overdue shops are far past due
(so any reasonable grace period still holds them), and one shop is over its limit without being
overdue. Histories give each shop its usual SKUs, typical quantities and learned slang.
"""

from __future__ import annotations

import random
from datetime import date, timedelta

from thokdesk.data.customers import CreditState, CustomerSpec
from thokdesk.data.spec import family_id
from thokdesk.domain import (
    Catalogue,
    CustomerHistory,
    CustomerTier,
    Invoice,
    PurchaseHistoryItem,
    SenderTier,
    Sku,
    StockLevel,
)

# Pieces on hand for SKUs that are deliberately short. Everything else gets 25-150 cases.
LOW_STOCK_PIECES: dict[str, int] = {
    "OIL-FORTUNE-SOY-1L": 200,  # 20 cases: a 50-case order can only be part-filled
    "BEV-THUMSUP-750": 72,
    "CHO-DAIRYMILK-40": 216,
    "NDL-MAGGI-MASALA-280": 48,
    "SNK-HALDIRAM-BHUJIA-1KG": 12,
    "TEA-TAJMAHAL-250": 24,
    "STP-INDIAGATE-CLASSIC-5KG": 12,
    "SOP-DETTOL-COOL-125": 48,
    "AGB-CYCLE-WOODS-50": 30,
}
OUT_OF_STOCK: tuple[str, ...] = (
    "OIL-SAFFOLA-GOLD-5L",
    "CHO-KITKAT-20",
    "DET-TIDE-PLUS-500",
    "BEV-THUMSUP-2250",
    "SNK-LAYS-CLASSIC-20",
)
RESERVED_PIECES: dict[str, int] = {"BEV-COKE-750": 240, "STP-AASHIRVAAD-ATTA-5KG": 20}

HISTORY_SIZE = {
    CustomerTier.RETAILER: (8, 11),
    CustomerTier.WHOLESALER: (14, 18),
    CustomerTier.MODERN_TRADE: (15, 15),
}
RETAIL_CASE_VALUE_CAP = 400_000  # paise; above this a shop buys in inners/strips, not cases


def build_stock(catalogue: Catalogue, rng: random.Random) -> list[StockLevel]:
    """Stock for every SKU: mostly healthy, a few low, a few out."""
    levels = []
    for sku in catalogue.skus:
        if sku.sku_id in OUT_OF_STOCK:
            on_hand = 0
        elif sku.sku_id in LOW_STOCK_PIECES:
            on_hand = LOW_STOCK_PIECES[sku.sku_id]
        else:
            on_hand = rng.randint(25, 150) * sku.pieces_per_case + rng.randint(
                0, sku.pieces_per_case - 1
            )
        reserved = RESERVED_PIECES.get(sku.sku_id, 0)
        levels.append(
            StockLevel(sku_id=sku.sku_id, on_hand_pieces=on_hand, reserved_pieces=reserved)
        )
    return levels


def trade_unit_pieces(sku: Sku, tier: CustomerTier) -> int:
    """Pieces in the unit a customer of ``tier`` usually orders ``sku`` in."""
    if tier is not CustomerTier.RETAILER:
        return sku.pieces_per_case
    if sku.pieces_per_case * sku.mrp_paise <= RETAIL_CASE_VALUE_CAP:
        return sku.pieces_per_case
    return sku.pieces_per_inner or sku.pieces_per_strip or sku.pieces_per_case


def _history_item(
    sku: Sku, spec: CustomerSpec, rng: random.Random, today: date
) -> PurchaseHistoryItem:
    unit = trade_unit_pieces(sku, spec.tier)
    if spec.tier is CustomerTier.WHOLESALER:
        units = rng.choice((5, 8, 10, 15, 20))
    elif spec.tier is CustomerTier.MODERN_TRADE:
        units = rng.choice((2, 3, 4, 5))
    else:
        units = rng.choice((1, 1, 2, 2, 3))
    median = units * unit
    return PurchaseHistoryItem(
        sku_id=sku.sku_id,
        times_ordered=rng.randint(3, 24),
        median_qty_pieces=median,
        max_qty_pieces=median * rng.choice((2, 2, 3)),
        last_ordered_on=today - timedelta(days=rng.randint(2, 35)),
    )


def build_history(
    spec: CustomerSpec, catalogue: Catalogue, rng: random.Random, today: date
) -> CustomerHistory:
    """One shop's purchase history: its anchor SKUs plus a random fill.

    The fill never adds a second SKU from a family or brand the shop already buys, so a family
    phrase ("parle g") resolves through history only where the anchors say it should.
    """
    by_id = catalogue.by_id()
    chosen = list(spec.usual)
    families = {family_id(s) for s in chosen}
    brands = {by_id[s].brand for s in chosen}
    low, high = HISTORY_SIZE[spec.tier]
    target = rng.randint(low, high)
    pool = [s.sku_id for s in catalogue.skus]
    rng.shuffle(pool)
    for sku_id in pool:
        if len(chosen) >= target:
            break
        sku = by_id[sku_id]
        if family_id(sku_id) in families or sku.brand in brands:
            continue
        chosen.append(sku_id)
        families.add(family_id(sku_id))
        brands.add(sku.brand)

    items = {s: _history_item(by_id[s], spec, rng, today) for s in chosen}
    for sku_id, median, maximum in spec.fixed_history:
        items[sku_id] = items[sku_id].model_copy(
            update={"median_qty_pieces": median, "max_qty_pieces": maximum}
        )
    return CustomerHistory(
        customer_id=spec.customer_id, items=items, learned_aliases=dict(spec.learned_aliases)
    )


def build_histories(
    specs: tuple[CustomerSpec, ...], catalogue: Catalogue, rng: random.Random, today: date
) -> list[CustomerHistory]:
    """Histories for every known (not unknown or blocked) customer."""
    return [
        build_history(spec, catalogue, rng, today)
        for spec in specs
        if spec.sender_tier is SenderTier.KNOWN
    ]


def _amount(spec: CustomerSpec, rng: random.Random) -> int:
    low, high = {
        CustomerTier.RETAILER: (4_000, 16_000),
        CustomerTier.WHOLESALER: (40_000, 120_000),
        CustomerTier.MODERN_TRADE: (25_000, 60_000),
    }[spec.tier]
    return rng.randint(low, high) * 100


def _ledger(spec: CustomerSpec, rng: random.Random, today: date) -> list[tuple[date, int, int]]:
    """(issued_on, amount, paid) rows for one customer's story."""
    days, limit = spec.credit_days, spec.credit_limit_rupees * 100
    paid_rows = [
        (today - timedelta(days=days + rng.randint(10, 40)), amount, amount)
        for amount in (_amount(spec, rng), _amount(spec, rng))
    ]
    match spec.credit_state:
        case CreditState.CLEAN:
            amount = min(_amount(spec, rng), limit // 4)
            recent = today - timedelta(days=rng.randint(1, max(1, days - 1)))
            paid = rng.choice((0, amount // 2))
            return [*paid_rows, (recent, amount, paid)]
        case CreditState.OVERDUE:
            if spec.customer_id == "C007":  # edge case 55: ₹38,000 overdue beyond 21 days
                return [*paid_rows, (date(2026, 10, 12), 3_800_000, 0)]
            issued = today - timedelta(days=2 * days + 30 + rng.randint(0, 20))
            return [*paid_rows, (issued, min(_amount(spec, rng) * 2, limit // 2), 0)]
        case CreditState.OVER_LIMIT:
            half = limit * 23 // 40  # two unpaid bills totalling 115% of the limit
            return [
                *paid_rows,
                (today - timedelta(days=5), half, 0),
                (today - timedelta(days=3), half, 0),
            ]
        case CreditState.DEFAULTED:
            return [(today - timedelta(days=120), 2_750_000, 0)]
        case _:
            return []


def build_invoices(
    specs: tuple[CustomerSpec, ...], rng: random.Random, today: date
) -> list[Invoice]:
    """The credit ledger: invoices for every customer, numbered in issue-date order."""
    rows = []
    for spec in specs:
        for issued, amount, paid in _ledger(spec, rng, today):
            rows.append((issued, spec.customer_id, amount, paid, spec.credit_days))
    rows.sort(key=lambda row: (row[0], row[1]))
    return [
        Invoice(
            invoice_id=f"INV-2627-{n:04d}",
            customer_id=customer_id,
            issued_on=issued,
            due_on=issued + timedelta(days=credit_days),
            amount_paise=amount,
            paid_paise=paid,
        )
        for n, (issued, customer_id, amount, paid, credit_days) in enumerate(rows, start=1)
    ]
