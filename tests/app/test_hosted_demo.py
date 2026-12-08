"""Run the sample messages in docs/demo.md through the offline web chat."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.app.support import WebClient
from thokdesk.app.demo import latest_order
from thokdesk.app.runtime import Runtime
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import OrderStatus


def _persona(client: WebClient, runtime: Runtime, name: str) -> Customer:
    assert name in client.get("/chat").text
    return next(shop for shop in runtime.world.customers if shop.shop_name == name)


def _replies(client: WebClient, sender: str, after: int = 0) -> list[dict[str, Any]]:
    entries = client.get(f"/chat/{sender}/messages", params={"after": after}).json()["entries"]
    return [entry for entry in entries if entry["direction"] == "out"]


def _send(client: WebClient, runtime: Runtime, sender: str, **form: str) -> list[dict[str, Any]]:
    previous = _replies(client, sender)
    cursor = previous[-1]["seq"] if previous else 0
    response = client.post(f"/chat/{sender}", data=form)
    assert response.status_code == 200 and runtime.worker.wait_idle(10)
    return _replies(client, sender, cursor)


def _tap(
    client: WebClient, runtime: Runtime, sender: str, card: dict[str, Any], title: str
) -> list[dict[str, Any]]:
    button = next(b for b in card["buttons"] if b["title"] == title)
    return _send(client, runtime, sender, button_id=button["id"], button_title=title)


@pytest.mark.parametrize(
    ("shop_name", "message", "status", "reply_text"),
    [
        (
            "Gupta Kirana Store",
            "टॉप रामेन 1 पेटी, लाइफबॉय 100 ग्राम 2 पेटी",
            OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
            ("Top Ramen Curry Noodles 70 g", "Lifebuoy Total 10 Soap 100 g", "हाँ, सही है"),
        ),
        (
            "Aggarwal Provision Store",
            "clinic plus 1 rupay 1 peti, bourbon 30 wala 2 peti",
            OrderStatus.HELD,
            ("₹11,656 ka purana bhugtaan baaki hai",),
        ),
        (
            "Khan General Store",
            "2 peti haldiram bhujia 1 kg",
            OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
            ("Haldiram's Aloo Bhujia 1 kg: 1 peti", "aapne 2 peti maange the; abhi 12 pcs"),
        ),
        (
            "Bansal Traders",
            "40 peti monaco ₹128 lagao",
            OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
            (
                "Monaco Classic Salted Biscuits 75 g",
                "₹128.50 per peti",
                "Delivery pe UPI se payment karenge to ₹128 kar denge",
            ),
        ),
        (
            "Malhotra Stores",
            "1 peti fortune tel",
            OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
            ("Fortune Kachi Ghani Mustard Oil 5 L: 1 peti",),
        ),
        (
            "Jain Super Store",
            "1 peti fortune tel",
            OrderStatus.NEEDS_CLARIFICATION,
            ("aapka matlab kaunsa hai?", "Mustard Oil 1 L", "Mustard Oil 5 L", "Soyabean Oil 15 L"),
        ),
        (
            "Yadav Kirana",
            "munch 10 wala 2 dabba, wheel 500 gram 2 peti",
            OrderStatus.HELD,
            ("₹46,000 baaki hai, isliye naya maal abhi ruka hua hai",),
        ),
        (
            "Chauhan General Store",
            "tide 500 gram 2 peti, kurkure masala 10 wala 2 peti",
            OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
            ("Kurkure Masala Munch 55 g (₹10 pack): 2 peti", "stock mein nahi: Tide Plus"),
        ),
    ],
)
def test_demo_samples(
    client: WebClient,
    runtime: Runtime,
    shop_name: str,
    message: str,
    status: OrderStatus,
    reply_text: tuple[str, ...],
) -> None:
    shop = _persona(client, runtime, shop_name)
    replies = _send(client, runtime, shop.wa_id, text=message)
    text = "\n".join(reply["text"] for reply in replies)
    assert all(fragment in text for fragment in reply_text), text
    order = latest_order(runtime, shop)
    assert order is not None and order.status is status


def test_demo_hinglish_order_reaches_owner_approval(client: WebClient, runtime: Runtime) -> None:
    shop = _persona(client, runtime, "Sharma General Store")
    [card] = _send(
        client, runtime, shop.wa_id, text="lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti"
    )
    assert "Lifebuoy Total 10 Soap 41 g (₹10 pack): 1 peti" in card["text"]
    assert "Maggi 2-Minute Masala Noodles 70 g (₹12 pack): 3 peti" in card["text"]
    assert "Kul: ₹4,322" in card["text"]
    [reply] = _tap(client, runtime, shop.wa_id, card, "Haan, sahi hai")
    assert "owner ki approval ke liye" in reply["text"]
    order = latest_order(runtime, shop)
    assert order is not None and order.status is OrderStatus.AWAITING_OWNER_APPROVAL
    [approval] = _replies(client, runtime.owner_id)
    _tap(client, runtime, runtime.owner_id, approval, "Approve")
    approved = latest_order(runtime, shop)
    assert approved is not None and approved.status is OrderStatus.APPROVED
    assert "pakka ho gaya hai" in _replies(client, shop.wa_id)[-1]["text"]


def test_demo_cancel_requires_the_button(client: WebClient, runtime: Runtime) -> None:
    shop = _persona(client, runtime, "Jain Super Store")
    [card] = _send(client, runtime, shop.wa_id, text="oreo 10 wala 1 peti, coke 750 2 peti")
    assert "Oreo Original Cream Biscuits 46 g (₹10 pack): 1 peti" in card["text"]
    assert "Coca-Cola 750 ml (₹40 pack): 2 peti" in card["text"]
    [reply] = _send(client, runtime, shop.wa_id, text="cancel order")
    assert "use the buttons under the summary" in reply["text"]
    pending = latest_order(runtime, shop)
    assert pending is not None and pending.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
    [confirmation] = _tap(client, runtime, shop.wa_id, card, "Cancel")
    assert "Order cancel kar diya gaya hai" in confirmation["text"]
    cancelled = latest_order(runtime, shop)
    assert cancelled is not None and cancelled.status is OrderStatus.CANCELLED


SAMPLES_DIR = Path(__file__).resolve().parents[2] / "web" / "public" / "samples"


@pytest.mark.parametrize(
    ("customer_id", "filename", "mime", "caption", "fragments"),
    [
        (
            "C026",
            "chit.png",
            "image/png",
            "yeh bhejna",
            ("Kurkure Masala Munch 26 g (₹5 pack): 2 pcs", "Parle-G Glucose Biscuits 130 g"),
        ),
        (
            "C027",
            "po-4471.pdf",
            "application/pdf",
            "",
            (
                "Parle-G Glucose Biscuits 65 g (₹5 pack): 2 cases",
                "Maggi 2-Minute Masala Noodles 280 g: 1 case",
                "Surf Excel Easy Wash Detergent Powder 1 kg: 1 case",
            ),
        ),
    ],
)
def test_demo_media_samples_are_read_back(
    client: WebClient,
    runtime: Runtime,
    customer_id: str,
    filename: str,
    mime: str,
    caption: str,
    fragments: tuple[str, ...],
) -> None:
    """The web demo's one-click photo and PDF samples (web/public/samples) offline."""
    shop = runtime.world.customer(customer_id)
    data = (SAMPLES_DIR / filename).read_bytes()
    response = client.post(
        f"/chat/{shop.wa_id}", data={"text": caption}, files={"file": (filename, data, mime)}
    )
    assert response.status_code == 200 and runtime.worker.wait_idle(10)
    replies = _replies(client, shop.wa_id)
    assert [r["kind"] for r in replies] == ["info", "readback"]
    assert all(fragment in replies[-1]["text"] for fragment in fragments), replies[-1]["text"]
    order = latest_order(runtime, shop)
    assert order is not None and order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
