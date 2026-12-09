"""The website's buyer and seller pages: storefronts with WhatsApp item numbers, and the seller
view of guest demo orders decided through the normal decision endpoint."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.app.support import WebClient
from tests.app.test_demo_menu import BUYER, REAL_OWNER, buy
from tests.app.test_routes import confirmed_order
from thokdesk.app.demo_menu import STOREFRONTS
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings
from thokdesk.domain.enums import OrderStatus
from thokdesk.domain.world import World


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


@pytest.fixture
def web(rt: Runtime) -> Iterator[WebClient]:
    with WebClient(create_app(rt.settings, runtime=rt)) as client:
        yield client


def test_storefronts_match_the_whatsapp_menu(web: WebClient, rt: Runtime) -> None:
    body = web.get("/api/v1/marketplace/storefronts").json()
    assert body["menu_on"] is True
    assert body["seller_code"] == rt.settings.demo_seller_code
    assert [f["name"] for f in body["storefronts"]] == [f.name for f in STOREFRONTS]
    assert [f["number"] for f in body["storefronts"]] == list(range(1, len(STOREFRONTS) + 1))
    first = body["storefronts"][0]
    assert first["items"], "the first storefront lists priced items"
    assert [i["number"] for i in first["items"]] == list(range(1, len(first["items"]) + 1))
    for item in first["items"]:
        assert item["case_price"]["paise"] > 0
        assert item["case_price"]["display"].startswith("₹")
    # Pricing a preview never registers a shop.
    assert all(c.customer_id != "GUEST-PREVIEW" for c in rt.world.customers)


def test_seller_sees_only_guest_orders_and_decides_them(web: WebClient, rt: Runtime) -> None:
    registered = confirmed_order(rt)
    order_id, _ = buy(rt, "1 x 2")
    body = web.get("/api/v1/marketplace/seller").json()
    ids = [o["order_id"] for o in body["waiting"]]
    assert order_id in ids
    assert registered.order_id not in ids
    row = next(o for o in body["waiting"] if o["order_id"] == order_id)
    assert row["guest"] is True
    assert row["storefront"] == STOREFRONTS[0].name
    assert {a["decision"] for a in row["actions"]} == {"approve", "reject"}
    assert rt.world.customer_by_wa_id(BUYER) is not None

    decided = web.post(
        f"/api/v1/orders/{order_id}/decision",
        json={"decision": "reject", "version": row["version"]},
    )
    assert decided.status_code == 200, decided.text
    assert rt.store.get_order(order_id).status is OrderStatus.REJECTED
    after = web.get("/api/v1/marketplace/seller").json()
    assert order_id not in [o["order_id"] for o in after["waiting"]]
    assert order_id in [o["order_id"] for o in after["decided"]]


def test_marketplace_needs_the_owner_token_when_one_is_set(
    settings: Settings, world: World
) -> None:
    locked = settings.model_copy(update={"owner_dashboard_token": "s3cret", "owner_login": True})
    runtime = build_runtime(locked, world=world, whatsapp=None)
    try:
        with WebClient(create_app(locked, runtime=runtime)) as client:
            assert client.get("/api/v1/marketplace/seller").status_code == 401
            ok = client.get(
                "/api/v1/marketplace/seller", headers={"Authorization": "Bearer s3cret"}
            )
            assert ok.status_code == 200
    finally:
        runtime.store.close()
