"""``decide`` with the real ``pricing.PriceEngine`` as its Quoter (integration check)."""

from __future__ import annotations

from tests.rules.factories import CATALOGUE, PARLE, SURF, context, line, order
from thokdesk.domain import (
    OrderAction,
    PriceBasis,
    PriceBook,
    PriceList,
    PriceListEntry,
    ReasonCode,
    UnitKind,
)
from thokdesk.pricing import PriceEngine
from thokdesk.rules import Quoter, decide


def _engine() -> Quoter:
    book = PriceBook(
        price_lists=[
            PriceList(
                price_list_id="PL-RETAIL",
                name="Retail (synthetic)",
                entries=[
                    PriceListEntry(sku_id=PARLE, unit=UnitKind.CASE, price_paise=64_800),
                    PriceListEntry(sku_id=SURF, unit=UnitKind.CASE, price_paise=20_000),
                ],
            )
        ]
    )
    return PriceEngine(book, CATALOGUE, offer_secret=b"test-secret")


def test_real_price_engine_satisfies_the_quoter_protocol() -> None:
    o = order(
        line(1, "2 peti parle ji", PARLE, "2", UnitKind.CASE),
        line(2, "1 peti surf", SURF, "1", UnitKind.CASE),
    )
    decision = decide(o, context(), _engine(), CATALOGUE)

    assert decision.action is OrderAction.ACCEPT
    quotes = [ln.quote for ln in decision.order.lines]
    assert all(q is not None and q.basis is PriceBasis.LIST_PRICE for q in quotes)
    assert decision.order.subtotal_paise == 2 * 64_800 + 20_000
    assert decision.order.reason_codes == [ReasonCode.BELOW_MOV]  # ₹1,496 < retail MOV ₹3,000
