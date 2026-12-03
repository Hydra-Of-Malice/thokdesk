"""Synthetic catalogue, customers, orders and a stub quoter for the rules tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

from thokdesk.domain import (
    Catalogue,
    Customer,
    CustomerHistory,
    InputKind,
    Invoice,
    Language,
    LineQuote,
    MatchCandidate,
    MatchResult,
    MatchStatus,
    Order,
    OrderLine,
    OrderLineDraft,
    PriceBasis,
    PurchaseHistoryItem,
    ReasonCode,
    Sku,
    StockLevel,
    UnitKind,
)
from thokdesk.rules import DecisionContext, ledger_summary

TODAY = date(2026, 12, 3)
NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)

PARLE = "PARLEG-70G"  # 144 per case, no inner
SURF = "SURF-1KG"  # 24 per case, 6 per inner
LUX_ROSE = "LUX-ROSE-100G"
LUX_JASMINE = "LUX-JASMINE-100G"
OIL = "FORTUNE-1L"  # 25 per case: 1.5 peti is 37.5 pieces
KURKURE = "KURKURE-MASALA-10"  # strips of 12


def _sku(sku_id: str, name: str, brand: str, pack: str, case: int, **extra: object) -> Sku:
    return Sku(
        sku_id=sku_id,
        name=name,
        brand=brand,
        category="test",
        pack_size=pack,
        mrp_paise=1000,
        pieces_per_case=case,
        hsn="0000",
        gst_bp=1800,
        **extra,  # type: ignore[arg-type]
    )


CATALOGUE = Catalogue(
    skus=[
        _sku(PARLE, "Parle-G 70 g", "Parle", "70 g", 144, price_point_paise=500),
        _sku(
            SURF,
            "Surf Excel Easy Wash Detergent Powder 1 kg",
            "Surf Excel",
            "1 kg",
            24,
            variant="Easy Wash",
            pieces_per_inner=6,
        ),
        _sku(LUX_ROSE, "Lux Soap Rose 100 g", "Lux", "100 g", 72, variant="Rose"),
        _sku(LUX_JASMINE, "Lux Soap Jasmine 100 g", "Lux", "100 g", 72, variant="Jasmine"),
        _sku(OIL, "Fortune Sunflower Oil 1 L", "Fortune", "1 L", 25),
        _sku(KURKURE, "Kurkure Masala Munch", "Kurkure", "₹10", 60, pieces_per_strip=12),
    ]
)

# Per-piece list prices for the stub quoter (paise).
PIECE_PRICES = {
    PARLE: 450,
    SURF: 12000,
    LUX_ROSE: 3500,
    LUX_JASMINE: 3500,
    OIL: 15000,
    KURKURE: 900,
}


@dataclass
class StubQuoter:
    """Prices a line at a fixed per-piece rate and checks a flat MOV."""

    mov_paise: int = 300000
    moq_pieces: dict[str, int] = field(default_factory=dict)
    calls: list[tuple[str, UnitKind, int]] = field(default_factory=list)

    def quote_line(self, customer: Customer, sku_id: str, unit: UnitKind, qty: int) -> LineQuote:
        """Quote ``qty`` ``unit`` at the list rate; below the stub MOQ adds the MOQ reason."""
        self.calls.append((sku_id, unit, qty))
        per_unit = CATALOGUE.get(sku_id).pieces_per(unit) or 1
        unit_price = PIECE_PRICES[sku_id] * per_unit
        codes = [ReasonCode.LIST_PRICE]
        if qty * per_unit < self.moq_pieces.get(sku_id, 0):
            codes.append(ReasonCode.BELOW_MOQ_STANDARD_RATE)
        return LineQuote(
            sku_id=sku_id,
            unit=unit,
            qty=qty,
            unit_price_paise=unit_price,
            line_total_paise=unit_price * qty,
            basis=PriceBasis.LIST_PRICE,
            reason_codes=codes,
        )

    def check_mov(self, customer: Customer, subtotal_paise: int) -> list[ReasonCode]:
        """``[BELOW_MOV]`` when the subtotal is under the stub MOV."""
        return [ReasonCode.BELOW_MOV] if subtotal_paise < self.mov_paise else []


def customer(**overrides: object) -> Customer:
    """A known Delhi kirana with a ₹50,000 limit and 14 credit days."""
    data: dict[str, object] = {
        "customer_id": "C001",
        "shop_name": "Sharma Kirana Store",
        "wa_id": "919800000001",
        "area": "Lajpat Nagar",
        "price_list_id": "PL-RETAIL",
        "credit_limit_paise": 5_000_000,
        "credit_days": 14,
    }
    data.update(overrides)
    return Customer.model_validate(data)


def invoice(
    invoice_id: str,
    amount: int,
    *,
    due_days_ago: int,
    paid: int = 0,
    customer_id: str = "C001",
) -> Invoice:
    """An invoice that fell due ``due_days_ago`` days before ``TODAY`` (negative: not yet due)."""
    due = date.fromordinal(TODAY.toordinal() - due_days_ago)
    issued = date.fromordinal(due.toordinal() - 14)
    return Invoice(
        invoice_id=invoice_id,
        customer_id=customer_id,
        issued_on=issued,
        due_on=due,
        amount_paise=amount,
        paid_paise=paid,
    )


def history(items: dict[str, tuple[int, int, int]]) -> CustomerHistory:
    """History from ``{sku_id: (times_ordered, median_pieces, max_pieces)}``."""
    return CustomerHistory(
        customer_id="C001",
        items={
            sku_id: PurchaseHistoryItem(
                sku_id=sku_id,
                times_ordered=times,
                median_qty_pieces=median,
                max_qty_pieces=largest,
                last_ordered_on=TODAY,
            )
            for sku_id, (times, median, largest) in items.items()
        },
    )


def context(
    *,
    cust: Customer | None = None,
    invoices: list[Invoice] | None = None,
    stock: dict[str, int] | None = None,
    hist: CustomerHistory | None = None,
    override: bool = False,
    readings: dict[str, str] | None = None,
) -> DecisionContext:
    """A decision context; stock defaults to plenty of everything."""
    cust = cust or customer()
    levels = stock if stock is not None else {s.sku_id: 10_000 for s in CATALOGUE.skus}
    return DecisionContext(
        customer=cust,
        ledger=ledger_summary(cust, invoices or [], TODAY),
        stock={k: StockLevel(sku_id=k, on_hand_pieces=v) for k, v in levels.items()},
        history=hist or CustomerHistory(customer_id=cust.customer_id),
        today=TODAY,
        owner_credit_override=override,
        readings=dict(readings or {}),
    )


def line(
    line_no: int,
    raw: str,
    sku_id: str | None = None,
    qty: str | None = None,
    unit: UnitKind | None = None,
    *,
    status: MatchStatus = MatchStatus.MATCHED,
    candidates: list[tuple[str, float]] | None = None,
    reason_codes: list[ReasonCode] | None = None,
) -> OrderLine:
    """An order line as the matcher would hand it over."""
    match = MatchResult(
        status=status,
        sku_id=sku_id,
        confidence=0.95 if status is MatchStatus.MATCHED else 0.4,
        candidates=[MatchCandidate(sku_id=s, score=sc) for s, sc in (candidates or [])],
    )
    draft = OrderLineDraft(
        raw_text=raw,
        product_text=raw,
        quantity=Decimal(qty) if qty is not None else None,
        unit=unit,
    )
    return OrderLine(
        line_no=line_no, draft=draft, match=match, reason_codes=list(reason_codes or [])
    )


def order(
    *lines: OrderLine,
    language: Language = Language.HINGLISH,
    reason_codes: list[ReasonCode] | None = None,
) -> Order:
    """An order in RECEIVED state, version 1."""
    return Order(
        order_id="O-1",
        customer_id="C001",
        input_kind=InputKind.TEXT,
        language=language,
        lines=list(lines),
        reason_codes=list(reason_codes or []),
        created_at=NOW,
        updated_at=NOW,
    )
