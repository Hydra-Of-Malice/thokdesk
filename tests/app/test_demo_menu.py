"""The WhatsApp buyer / seller demo menu: "hi", the storefronts, ordering by item number, the
demo seller code and a seller deciding a guest order on WhatsApp."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.app.support import button_for, inbound
from thokdesk.app.demo_menu import STOREFRONTS, DemoMenu, ShopItem
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings
from thokdesk.domain.enums import OrderStatus, SenderTier
from thokdesk.domain.messages import Button, GateResult
from thokdesk.domain.world import World

BUYER = "919812345678"
SELLER = "919811112222"
REAL_OWNER = "919000000999"
CODE = "1234567890"


@pytest.fixture
def rt(settings: Settings, world: World) -> Iterator[Runtime]:
    values: dict[str, Any] = {
        "guest_demo": True,
        "thokdesk_shared_number": True,
        "guest_greetings": "hi,hello",
        "owner_wa_id": REAL_OWNER,
        "public_base_url": "https://desk.example",
    }
    runtime = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
    yield runtime
    runtime.store.close()


def send(rt: Runtime, text: str, sender: str = BUYER) -> list[GateResult]:
    return rt.pipeline.handle(inbound(sender, text, channel="whatsapp"))


def press(rt: Runtime, payload: str, sender: str = BUYER) -> list[GateResult]:
    title = payload.split(":", 1)[-1].title()
    return rt.pipeline.handle(
        inbound(sender, button=Button(id=payload, title=title), channel="whatsapp")
    )


def released(results: list[GateResult], kind: str | None = None) -> list[GateResult]:
    return [r for r in results if r.released and (kind is None or r.message.kind == kind)]


def texts(results: list[GateResult]) -> str:
    return "\n".join(r.message.text for r in released(results))


def buy(rt: Runtime, order: str = "1 x 2", sender: str = BUYER) -> tuple[str, list[GateResult]]:
    """hi, Buyer, shop 1, an order, Yes. Returns the order id and the confirm results."""
    send(rt, "hi", sender)
    send(rt, "1", sender)
    send(rt, "1", sender)
    readback = send(rt, order, sender)
    assert released(readback, "readback"), [r.message.kind for r in readback]
    order_id = released(readback, "readback")[0].message.order_id
    assert order_id is not None
    confirmed = rt.pipeline.handle(
        inbound(sender, button=button_for(readback, sender, 0), channel="whatsapp")
    )
    return order_id, confirmed


def test_hi_asks_buyer_or_seller(rt: Runtime) -> None:
    results = released(send(rt, "hi"))
    assert len(results) == 1
    message = results[0].message
    assert "Buyer" in message.text and "Seller" in message.text and CODE in message.text
    assert [b.title for b in message.buttons] == ["Buyer", "Seller"]
    assert rt.world.customer_by_wa_id(BUYER) is None  # nothing registered yet


def test_buyer_sees_the_shops_then_one_shops_priced_list(rt: Runtime) -> None:
    send(rt, "hi")
    shops = texts(press(rt, "demo:buyer"))
    assert all(f.name in shops for f in STOREFRONTS)
    customer = rt.world.customer_by_wa_id(BUYER)
    assert customer is not None and customer.sender_tier is SenderTier.KNOWN
    listing = released(send(rt, "1"))
    assert len(listing) == 1, [r.message.text for r in listing]
    text = listing[0].message.text
    assert text.startswith(STOREFRONTS[0].name) and "₹" in text and "per case" in text


def test_a_wrong_shop_number_shows_the_list_again(rt: Runtime) -> None:
    send(rt, "hi")
    send(rt, "1")
    assert "Choose a shop" in texts(send(rt, "9"))


def test_item_numbers_become_an_order(rt: Runtime) -> None:
    order_id, confirmed = buy(rt)
    order = rt.store.get_order(order_id)
    assert order is not None and order.lines and order.lines[0].qty_in_unit == 2
    wait = released(confirmed, "seller_wait")[0].message.text
    assert STOREFRONTS[0].name in wait and "Seller" in wait and CODE not in wait


def test_picks_parser() -> None:
    items = [ShopItem(1, "A", "Alpha 50 g", 24, 1000), ShopItem(2, "B", "Beta 1 L", 12, 2000)]
    assert DemoMenu.picks("1 x 2, 2*3", items) == "Alpha 50 g 2 peti, Beta 1 L 3 peti"
    assert DemoMenu.picks("2", items) == "Beta 1 L 1 peti"
    assert DemoMenu.picks("parle g 2 peti", items) is None
    assert DemoMenu.picks("7 x 1", items) is None


def test_seller_needs_the_code(rt: Runtime) -> None:
    send(rt, "hi", SELLER)
    prompt = texts(send(rt, "2", SELLER))
    assert CODE in prompt
    assert "not right" in texts(send(rt, "1111", SELLER))
    assert not rt.pipeline.menu.is_seller(SELLER)
    assert "You are in as the seller" in texts(send(rt, CODE, SELLER))
    assert rt.pipeline.menu.is_seller(SELLER)


def test_seller_approves_a_buyer_order_on_whatsapp(rt: Runtime) -> None:
    order_id, _ = buy(rt)
    send(rt, "hi", SELLER)
    send(rt, "2", SELLER)
    dashboard = send(rt, CODE, SELLER)
    assert order_id in texts(dashboard)
    cards = [r for r in released(dashboard, "owner_card") if r.message.to == SELLER]
    assert cards and cards[0].message.order_id == order_id
    tapped = rt.pipeline.handle(
        inbound(SELLER, button=button_for(cards, SELLER, 0), channel="whatsapp")
    )
    order = rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.APPROVED
    assert [r.message.to for r in released(tapped, "confirmation")] == [BUYER]
    assert f"Order {order_id} is now approved" in texts(tapped)


def test_a_logged_in_seller_gets_new_orders_pushed(rt: Runtime) -> None:
    send(rt, "hi", SELLER)
    send(rt, "2", SELLER)
    send(rt, CODE, SELLER)
    order_id, confirmed = buy(rt)
    pushed = [r for r in released(confirmed, "owner_card") if r.message.to == SELLER]
    assert pushed and pushed[0].message.order_id == order_id


def test_one_phone_can_buy_then_sell(rt: Runtime) -> None:
    order_id, _ = buy(rt)
    assert "Who are you" in texts(send(rt, "exit"))
    send(rt, "2")
    dashboard = send(rt, CODE)
    cards = [r for r in released(dashboard, "owner_card") if r.message.to == BUYER]
    assert cards
    rt.pipeline.handle(inbound(BUYER, button=button_for(cards, BUYER, 0), channel="whatsapp"))
    order = rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.APPROVED


def test_a_demo_seller_cannot_decide_a_registered_shops_order(rt: Runtime) -> None:
    shop = next(
        c
        for c in rt.world.customers
        if c.sender_tier is SenderTier.KNOWN and c.credit_limit_paise and c.wa_id
    )
    readback = rt.pipeline.handle(inbound(shop.wa_id, "Parle-G 5 peti", channel="whatsapp"))
    confirmed = rt.pipeline.handle(
        inbound(shop.wa_id, button=button_for(readback, shop.wa_id, 0), channel="whatsapp")
    )
    card = [r for r in released(confirmed, "owner_card") if r.message.to == REAL_OWNER]
    assert card
    order_id = card[0].message.order_id
    send(rt, "hi", SELLER)
    send(rt, "2", SELLER)
    send(rt, CODE, SELLER)
    rt.pipeline.handle(inbound(SELLER, button=button_for(card, REAL_OWNER, 0), channel="whatsapp"))
    order = rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.AWAITING_OWNER_APPROVAL


def test_the_owner_gets_the_menu_with_an_owner_option(rt: Runtime) -> None:
    results = released(send(rt, "hi", REAL_OWNER))
    assert len(results) == 1 and "Who are you" in results[0].message.text
    assert [b.title for b in results[0].message.buttons] == ["Buyer", "Seller", "Owner"]
    summary = texts(send(rt, "3", REAL_OWNER))
    assert "Nothing waits for you" in summary or "await your approval" in summary
    assert rt.pipeline.menu.get(REAL_OWNER) is None  # back to the owner's own flow


def test_the_owner_can_buy_then_decide_as_seller(rt: Runtime) -> None:
    order_id, confirmed = buy(rt, sender=REAL_OWNER)
    assert released(confirmed, "seller_wait")
    send(rt, "exit", REAL_OWNER)
    assert CODE in texts(send(rt, "2", REAL_OWNER))
    dashboard = send(rt, CODE, REAL_OWNER)
    cards = [r for r in released(dashboard, "owner_card") if r.message.order_id == order_id]
    assert cards
    tapped = rt.pipeline.handle(
        inbound(REAL_OWNER, button=button_for(cards, REAL_OWNER, 0), channel="whatsapp")
    )
    order = rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.APPROVED
    assert released(tapped, "confirmation")


def test_the_seller_asks_for_a_passcode(rt: Runtime) -> None:
    send(rt, "hi", SELLER)
    prompt = texts(send(rt, "2", SELLER))
    assert "passcode" in prompt and CODE in prompt and "password" not in prompt.lower()


def test_menu_off_without_the_guest_demo(settings: Settings, world: World) -> None:
    runtime = build_runtime(
        settings.model_copy(update={"thokdesk_shared_number": True, "guest_greetings": "hi"}),
        world=world,
        whatsapp=None,
    )
    try:
        assert runtime.pipeline.handle(inbound(BUYER, "hi", channel="whatsapp")) == []
    finally:
        runtime.store.close()


def test_menu_state_survives_a_restart(rt: Runtime, settings: Settings, world: World) -> None:
    order_id, _ = buy(rt)
    send(rt, "hi", SELLER)
    send(rt, "2", SELLER)
    send(rt, CODE, SELLER)
    values: dict[str, Any] = {
        "guest_demo": True,
        "thokdesk_shared_number": True,
        "guest_greetings": "hi,hello",
        "owner_wa_id": REAL_OWNER,
        "public_base_url": "https://desk.example",
    }
    again = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
    try:
        menu = again.pipeline.menu
        session = menu.get(BUYER)
        assert session is not None and session.mode == "shop" and session.shop == 1
        assert menu.is_seller(SELLER)
        assert menu.shop_of(order_id) == STOREFRONTS[0].name
        send(again, "STOP")
        assert menu.get(BUYER) is None
    finally:
        again.store.close()
