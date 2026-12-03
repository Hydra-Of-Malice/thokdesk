"""``apply_offer`` and ``offer_applied``: putting a verified offer on an order line."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from tests.pricing.synthetic import BISCUIT, SHARMA, SOAP, make_customer
from thokdesk.domain import (
    InputKind,
    Language,
    LineStatus,
    Offer,
    Order,
    OrderLine,
    OrderLineDraft,
    PriceAsk,
    PriceBasis,
    QuantitySlab,
    ReasonCode,
    UnitKind,
)
from thokdesk.pricing import PriceEngine, apply_offer, offer_applied

NOW = datetime(2026, 12, 3, 4, 30, tzinfo=UTC)


def _line(no: int, engine: PriceEngine, sku_id: str, unit: UnitKind, qty: int) -> OrderLine:
    quote = engine.quote_line(make_customer(SHARMA), sku_id, unit, qty)
    return OrderLine(
        line_no=no,
        draft=OrderLineDraft(raw_text=f"{sku_id} {qty}", product_text=sku_id),
        sku_id=sku_id,
        unit=unit,
        qty_in_unit=Decimal(qty),
        status=LineStatus.OK,
        quote=quote,
    )


def _order(*lines: OrderLine, customer_id: str = SHARMA) -> Order:
    return Order(
        order_id="TD-ABCDEF",
        customer_id=customer_id,
        input_kind=InputKind.TEXT,
        language=Language.HINGLISH,
        lines=list(lines),
        subtotal_paise=sum(line.quote.line_total_paise for line in lines if line.quote),
        created_at=NOW,
        updated_at=NOW,
    )


def _offer(engine: PriceEngine, *, qty: int = 100, ask: int = 12550) -> Offer:
    """The engine's AGENT counter for 100 biscuit cases (₹126 against the ₹126.50 slab)."""
    price_ask = PriceAsk(
        customer_id=SHARMA,
        sku_id=BISCUIT,
        unit=UnitKind.CASE,
        qty=qty,
        asked_unit_price_paise=ask,
        raw_text="100 carton 125.50 lagao",
    )
    outcome = engine.evaluate_ask(price_ask, make_customer(SHARMA))
    assert outcome.counter_offer is not None
    return outcome.counter_offer


def test_the_covered_line_is_repriced_and_the_subtotal_follows(engine: PriceEngine) -> None:
    biscuit = _line(1, engine, BISCUIT, UnitKind.CASE, 100)
    soap = _line(2, engine, SOAP, UnitKind.CASE, 2)
    order = _order(biscuit, soap)
    offer = _offer(engine)
    assert offer.unit_price_paise == 12600

    updated = apply_offer(order, offer)

    assert updated is not None
    quote = updated.lines[0].quote
    assert quote is not None
    assert (quote.unit_price_paise, quote.line_total_paise) == (12600, 1_260_000)
    assert quote.basis is PriceBasis.NEGOTIATED
    assert ReasonCode.PRICE_ASK_ACCEPTED in quote.reason_codes
    assert quote.next_slab is None
    assert updated.lines[1] == soap  # other lines untouched
    assert updated.subtotal_paise == order.subtotal_paise - 1_265_000 + 1_260_000
    assert order.lines[0].quote.unit_price_paise == 12650  # the input is not mutated


def test_offer_applied_once_the_line_carries_the_offer(engine: PriceEngine) -> None:
    order = _order(_line(1, engine, BISCUIT, UnitKind.CASE, 100))
    offer = _offer(engine)
    assert not offer_applied(order, offer)
    updated = apply_offer(order, offer)
    assert updated is not None and offer_applied(updated, offer)
    in_pieces = offer.model_copy(update={"unit": UnitKind.PIECE})
    assert not offer_applied(updated, in_pieces)


@pytest.mark.parametrize(
    ("unit", "qty"),
    [(UnitKind.CASE, 99), (UnitKind.PIECE, 1200)],
    ids=["below the offer's minimum quantity", "a different unit"],
)
def test_lines_the_offer_does_not_cover_are_left_alone(
    engine: PriceEngine, unit: UnitKind, qty: int
) -> None:
    order = _order(_line(1, engine, BISCUIT, unit, qty))
    assert apply_offer(order, _offer(engine)) is None


def test_an_offer_for_another_shop_never_applies(engine: PriceEngine) -> None:
    order = _order(_line(1, engine, BISCUIT, UnitKind.CASE, 100), customer_id="C-OTHER")
    assert apply_offer(order, _offer(engine)) is None


def test_an_offer_never_raises_a_line_price(engine: PriceEngine) -> None:
    line = _line(1, engine, BISCUIT, UnitKind.CASE, 100)
    cheaper = line.quote.model_copy(update={"unit_price_paise": 12500, "line_total_paise": 1250000})
    order = _order(line.model_copy(update={"quote": cheaper}))
    assert apply_offer(order, _offer(engine)) is None


def test_lines_without_a_quote_are_skipped(engine: PriceEngine) -> None:
    unpriced = _line(1, engine, BISCUIT, UnitKind.CASE, 100).model_copy(update={"quote": None})
    priced = _line(2, engine, BISCUIT, UnitKind.CASE, 100)
    updated = apply_offer(_order(unpriced, priced), _offer(engine))
    assert updated is not None
    assert updated.lines[0].quote is None
    assert updated.lines[1].quote.basis is PriceBasis.NEGOTIATED


def test_a_slab_hint_is_dropped_with_the_negotiated_price(engine: PriceEngine) -> None:
    line = _line(1, engine, BISCUIT, UnitKind.CASE, 100)
    slab = QuantitySlab(sku_id=BISCUIT, unit=UnitKind.CASE, min_qty=200, price_paise=12500)
    order = _order(
        line.model_copy(update={"quote": line.quote.model_copy(update={"next_slab": slab})})
    )
    updated = apply_offer(order, _offer(engine))
    assert updated is not None and updated.lines[0].quote.next_slab is None
