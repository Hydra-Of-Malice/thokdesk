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


def login(rt: Runtime, sender: str = SELLER, shop: str = "0") -> list[GateResult]:
    """hi, Seller, the passcode, then the shop pick ("0" = all shops). Returns the dashboard."""
    send(rt, "hi", sender)
    send(rt, "2", sender)
    asked = send(rt, CODE, sender)
    assert "Which shop do you run" in texts(asked)
    return send(rt, shop, sender)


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
    asked = texts(send(rt, CODE, SELLER))
    assert "Which shop do you run" in asked and "0. All shops" in asked
    assert "5. Mittal Pooja Store" in asked
    assert rt.pipeline.menu.is_seller(SELLER)
    assert "You are in as the seller" in texts(send(rt, "0", SELLER))


def test_seller_approves_a_buyer_order_on_whatsapp(rt: Runtime) -> None:
    order_id, _ = buy(rt)
    dashboard = login(rt)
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
    login(rt)
    order_id, confirmed = buy(rt)
    pushed = [r for r in released(confirmed, "owner_card") if r.message.to == SELLER]
    assert pushed and pushed[0].message.order_id == order_id


def test_one_phone_can_buy_then_sell(rt: Runtime) -> None:
    order_id, _ = buy(rt)
    assert "Who are you" in texts(send(rt, "exit"))
    send(rt, "2")
    send(rt, CODE)
    dashboard = send(rt, "0")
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
    login(rt)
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
    send(rt, CODE, REAL_OWNER)
    dashboard = send(rt, "0", REAL_OWNER)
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
    login(rt, shop="2")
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
        assert menu.seller_shop(SELLER) == "gupta"
        assert menu.shop_of(order_id) == STOREFRONTS[0].name
        assert again.store.order_storefront(order_id) == "sharma"
        send(again, "STOP")
        assert menu.get(BUYER) is None
    finally:
        again.store.close()


def second_order(rt: Runtime, pick: str, order: str, sender: str) -> str:
    """hi, Buyer, shop ``pick``, an order, Yes. Returns the order id."""
    send(rt, "hi", sender)
    send(rt, "1", sender)
    send(rt, pick, sender)
    readback = send(rt, order, sender)
    order_id = released(readback, "readback")[0].message.order_id
    assert order_id is not None
    rt.pipeline.handle(inbound(sender, button=button_for(readback, sender, 0), channel="whatsapp"))
    return order_id


def test_the_seller_dashboard_lists_only_the_chosen_shops_orders(rt: Runtime) -> None:
    sharma_id, _ = buy(rt)  # shop 1: Sharma
    other = "919833333333"
    gupta_id = second_order(rt, "2", "1 x 1", other)
    dashboard = login(rt, shop="1")
    body = texts(dashboard)
    assert "Orders for Sharma Wholesale Mart" in body
    assert sharma_id in body and gupta_id not in body
    assert {r.message.order_id for r in released(dashboard, "owner_card")} == {sharma_id}
    # "shop" goes back to the question; "0" then shows everything.
    assert "Which shop do you run" in texts(send(rt, "shop", SELLER))
    everything = send(rt, "0", SELLER)
    assert "Orders for all shops" in texts(everything)
    assert sharma_id in texts(everything) and gupta_id in texts(everything)
    # The Change shop button does the same.
    assert "Which shop do you run" in texts(press(rt, "demo:shop", SELLER))


def test_new_orders_are_pushed_only_to_sellers_of_that_shop(rt: Runtime) -> None:
    login(rt, SELLER, shop="2")  # Gupta
    other_seller = "919844444444"
    login(rt, other_seller, shop="1")  # Sharma
    all_seller = "919855555555"
    login(rt, all_seller, shop="0")
    order_id, confirmed = buy(rt)  # a Sharma order
    pushed = {r.message.to for r in released(confirmed, "owner_card")}
    assert other_seller in pushed and all_seller in pushed and SELLER not in pushed
    assert order_id


def test_a_stored_session_without_seller_shop_asks_the_shop_question(
    rt: Runtime, settings: Settings, world: World
) -> None:
    send(rt, "hi", SELLER)
    send(rt, "2", SELLER)
    send(rt, CODE, SELLER)
    session = rt.pipeline.menu.get(SELLER)
    assert session is not None
    data = rt.store.menu_sessions()[SELLER]
    data.pop("seller_shop", None)
    data["mode"] = "seller"
    rt.store.put_menu_session(SELLER, data)
    values: dict[str, Any] = {
        "guest_demo": True,
        "thokdesk_shared_number": True,
        "guest_greetings": "hi,hello",
        "owner_wa_id": REAL_OWNER,
    }
    again = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
    try:
        assert again.pipeline.menu.seller_shop(SELLER) is None
        assert again.pipeline.menu.is_seller(SELLER)
        assert "Which shop do you run" in texts(
            send(again, "hi", SELLER) + send(again, "2", SELLER)
        )
    finally:
        again.store.close()


def test_a_seller_can_decide_any_guest_order_whatever_shop_they_run(rt: Runtime) -> None:
    all_seller = "919855555555"
    login(rt, all_seller, shop="0")
    login(rt, SELLER, shop="2")  # runs Gupta
    order_id, confirmed = buy(rt)  # a Sharma order
    cards = [r for r in released(confirmed, "owner_card") if r.message.to == all_seller]
    assert cards
    rt.pipeline.handle(inbound(SELLER, button=button_for(cards, all_seller, 0), channel="whatsapp"))
    order = rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.APPROVED
