"""Synthetic data and stub providers for the replies tests (made-up shops, prices and SKUs)."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, date, datetime
from decimal import Decimal

from thokdesk.domain import (
    Catalogue,
    Clarification,
    Customer,
    Decision,
    GuardVerdict,
    InputKind,
    Language,
    LedgerSummary,
    LineQuote,
    LineStatus,
    NegotiationOutcome,
    Offer,
    Order,
    OrderAction,
    OrderLine,
    OrderLineDraft,
    PriceAsk,
    PriceBand,
    PriceBasis,
    ReasonCode,
    Sku,
    UnitKind,
)
from thokdesk.providers.base import ProviderError

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
VALID_UNTIL = datetime(2026, 12, 4, 12, 30, tzinfo=UTC)  # 4 Dec, 6:00 PM IST
SECRET = b"test-offer-secret"


def _sku(sku_id: str, name: str, case: int, **extra: object) -> Sku:
    return Sku(
        sku_id=sku_id,
        name=name,
        brand=name.split()[0],
        category="fmcg",
        pack_size="std",
        mrp_paise=2000,
        pieces_per_case=case,
        hsn="1905",
        gst_bp=1800,
        **extra,
    )


def catalogue() -> Catalogue:
    """Six synthetic SKUs; two soaps make an ambiguous pair."""
    return Catalogue(
        skus=[
            _sku("PARLEG70", "Parle-G 70 g", 144, pieces_per_inner=12),
            _sku("SURF1KG", "Surf Excel Easy Wash 1 kg", 12, pieces_per_inner=6),
            _sku("KURK40", "Kurkure Masala Munch 40 g", 120, pieces_per_strip=12),
            _sku("LUX100", "Lux Soap 100 g", 72),
            _sku("LIFEB125", "Lifebuoy Soap 125 g", 72),
            _sku("MAGGI12", "Maggi Masala Noodles 12-pack", 12),
        ]
    )


SACHET_NAME = "Clinic Plus Shampoo Sachet 5.5 ml (₹1 pack)"


def sachet_catalogue() -> Catalogue:
    """The six synthetic SKUs plus a ₹1 shampoo sachet whose name carries a pack size and a
    price point, the way sachet names in a real FMCG catalogue do."""
    sachet = _sku("CLINIC1", SACHET_NAME, 960, pieces_per_strip=16)
    return Catalogue(skus=[*catalogue().skus, sachet])


def line(
    line_no: int,
    sku_id: str | None,
    qty: str,
    unit: UnitKind,
    pieces: int | None,
    quote: LineQuote | None,
    *,
    status: LineStatus = LineStatus.OK,
    filled: int | None = None,
    product_text: str = "maal",
) -> OrderLine:
    """One order line with a draft that echoes the buyer's words."""
    return OrderLine(
        line_no=line_no,
        draft=OrderLineDraft(raw_text=f"{qty} {product_text}", product_text=product_text),
        sku_id=sku_id,
        unit=unit,
        qty_in_unit=Decimal(qty),
        qty_pieces=pieces,
        filled_pieces=filled,
        quote=quote,
        status=status,
    )


def quote(sku_id: str, unit: UnitKind, qty: int, unit_price: int, **extra: object) -> LineQuote:
    """A quote whose line total is qty x unit price."""
    return LineQuote(
        sku_id=sku_id,
        unit=unit,
        qty=qty,
        unit_price_paise=unit_price,
        line_total_paise=qty * unit_price,
        basis=PriceBasis.LIST_PRICE,
        **extra,
    )


def order(lines: list[OrderLine], **extra: object) -> Order:
    """Order A123 for shop C001; the subtotal is the sum of the quoted line totals."""
    subtotal = sum(x.quote.line_total_paise for x in lines if x.quote is not None)
    fields: dict[str, object] = {
        "order_id": "A123",
        "customer_id": "C001",
        "input_kind": InputKind.TEXT,
        "language": Language.HINGLISH,
        "lines": lines,
        "subtotal_paise": subtotal,
        "created_at": NOW,
        "updated_at": NOW,
    }
    fields.update(extra)
    return Order(**fields)  # type: ignore[arg-type]


def standard_order(**extra: object) -> Order:
    """Demo case 1: 2 peti Parle-G, 1 dabba Surf, 3 ladi Kurkure. Subtotal ₹2,232.50."""
    return order(
        [
            line(
                1, "PARLEG70", "2", UnitKind.CASE, 288, quote("PARLEG70", UnitKind.CASE, 2, 60000)
            ),
            line(2, "SURF1KG", "1", UnitKind.INNER, 6, quote("SURF1KG", UnitKind.INNER, 1, 69050)),
            line(3, "KURK40", "3", UnitKind.STRIP, 36, quote("KURK40", UnitKind.STRIP, 3, 11400)),
        ],
        **extra,
    )


def decision(
    the_order: Order,
    action: OrderAction = OrderAction.ACCEPT,
    *,
    clarifications: list[Clarification] | None = None,
    reasons: list[ReasonCode] | None = None,
    explanation: list[str] | None = None,
) -> Decision:
    """A Decision around ``the_order``."""
    return Decision(
        order=the_order,
        action=action,
        clarifications=clarifications or [],
        reason_codes=reasons or [],
        explanation=explanation or [],
    )


def customer() -> Customer:
    """Synthetic shop C001."""
    return Customer(
        customer_id="C001",
        shop_name="Sharma Kirana Store",
        wa_id="919800000001",
        area="Lajpat Nagar",
        price_list_id="STD",
        credit_limit_paise=6000000,
        credit_days=30,
    )


def ledger() -> LedgerSummary:
    """₹52,000 outstanding, ₹18,400 of it overdue for 45 days."""
    return LedgerSummary(
        customer_id="C001",
        as_of=date(2026, 12, 3),
        outstanding_paise=5200000,
        overdue_paise=1840000,
        oldest_overdue_days=45,
    )


def _payload(offer: Offer) -> bytes:
    fields = offer.model_dump(mode="json", exclude={"signature"})
    return json.dumps(fields, sort_keys=True).encode()


def sign(offer: Offer) -> Offer:
    """Sign an offer the way a pricing engine would (HMAC over its canonical fields)."""
    mac = hmac.new(SECRET, _payload(offer), hashlib.sha256).hexdigest()
    return offer.model_copy(update={"signature": mac})


def verify(offer: Offer) -> bool:
    """Check an offer's signature."""
    expected = hmac.new(SECRET, _payload(offer), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, offer.signature)


def offer(
    price: int,
    *,
    conditions: list[str] | None = None,
    customer_id: str = "C001",
    issued_by: str = "engine",
) -> Offer:
    """A signed offer on 100 cases of Maggi, valid till 4 Dec 6 PM IST. Pass
    ``issued_by="owner"`` for a price the owner approved."""
    return sign(
        Offer(
            offer_id=f"OF-{price}",
            customer_id=customer_id,
            sku_id="MAGGI12",
            unit=UnitKind.CASE,
            min_qty=100,
            unit_price_paise=price,
            valid_until=VALID_UNTIL,
            conditions=conditions or [],
            issued_by=issued_by,
        )
    )


def outcome(
    band: PriceBand,
    codes: list[ReasonCode],
    counter: Offer | None,
    *,
    needs_owner: bool = False,
    recommendation: int | None = None,
) -> NegotiationOutcome:
    """Buyer asks ₹116 per case for 100 cases of Maggi; the slab (reference) price is ₹126.50."""
    return NegotiationOutcome(
        ask=PriceAsk(
            customer_id="C001",
            sku_id="MAGGI12",
            unit=UnitKind.CASE,
            qty=100,
            asked_unit_price_paise=11600,
            raw_text="100 carton chahiye, 116 lagao",
        ),
        band=band,
        reference_price_paise=12650,
        counter_offer=counter,
        needs_owner=needs_owner,
        owner_recommendation_paise=recommendation,
        reason_codes=codes,
    )


class StubGuard:
    """Allows everything unless the text contains ``bad_word``; records what it saw."""

    name = "stub-guard"

    def __init__(self, bad_word: str = "zzz-unsafe") -> None:
        self.bad_word = bad_word
        self.seen: list[str] = []

    def check(self, text: str, *, language: Language | None = None) -> GuardVerdict:
        """Return an unsafe verdict when ``bad_word`` appears."""
        self.seen.append(text)
        allowed = self.bad_word not in text
        return GuardVerdict(allowed=allowed, label="safe" if allowed else "unsafe", model=self.name)


class BrokenGuard:
    """A guard whose backend is down."""

    name = "broken-guard"

    def check(self, text: str, *, language: Language | None = None) -> GuardVerdict:
        """Always fail."""
        raise ProviderError("guard endpoint timed out")


class StubLLM:
    """Returns a fixed reply (or raises), recording the prompt it got."""

    name = "stub-llm"

    def __init__(self, reply: str | None = None, *, fail: bool = False) -> None:
        self.reply = reply
        self.fail = fail
        self.prompts: list[str] = []

    def generate_text(self, *, system: str, prompt: str, max_tokens: int = 400) -> str:
        """Return the canned reply."""
        self.prompts.append(prompt)
        if self.fail or self.reply is None:
            raise ProviderError("llm unavailable")
        return self.reply
