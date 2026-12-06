"""Owner master data: new shops, edits, blocking, taught phrases, stock adjustments."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.app.support import WebClient, inbound
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings
from thokdesk.domain.enums import SenderTier
from thokdesk.domain.world import World

NEW_SHOP = {
    "shop_name": "Naya Kirana Store",
    "wa_id": "919811122233",
    "area": "Lajpat Nagar",
    "credit_limit_paise": 2000000,
    "credit_days": 15,
}


@pytest.fixture
def own_runtime(settings: Settings, world: World) -> Iterator[Runtime]:
    """A runtime on a private copy of the world (these tests change it)."""
    rt = build_runtime(settings, world=world.model_copy(deep=True), whatsapp=None)
    yield rt
    rt.store.close()


@pytest.fixture
def web(own_runtime: Runtime) -> Iterator[WebClient]:
    with WebClient(create_app(own_runtime.settings, runtime=own_runtime)) as client:
        yield client


def test_register_a_shop_and_it_survives_a_restart(
    web: WebClient, own_runtime: Runtime, settings: Settings, world: World
) -> None:
    response = web.post("/api/v1/customers", json=NEW_SHOP)
    assert response.status_code == 201, response.text
    shop = response.json()
    assert shop["customer_id"].startswith("C")
    assert own_runtime.world.customer_by_wa_id("919811122233") is not None
    assert web.post("/api/v1/customers", json=NEW_SHOP).status_code == 422  # same number
    bad = {**NEW_SHOP, "wa_id": "+91 98"}
    assert web.post("/api/v1/customers", json=bad).status_code == 422

    restarted = build_runtime(settings, world=world.model_copy(deep=True), whatsapp=None)
    try:
        again = restarted.world.customer_by_wa_id("919811122233")
        assert again is not None and again.customer_id == shop["customer_id"]
        assert again.credit_limit_paise == 2000000
    finally:
        restarted.store.close()


def test_a_registered_shop_is_served_as_known(web: WebClient, own_runtime: Runtime) -> None:
    web.post("/api/v1/customers", json=NEW_SHOP)
    results = own_runtime.pipeline.handle(inbound("919811122233", "2 peti parle g"))
    texts = " ".join(r.message.text for r in results)
    assert own_runtime.store.list_orders(None, customer_id=None)  # an order was opened
    assert "enquir" not in texts.lower()


def test_edit_and_block_a_shop(web: WebClient, own_runtime: Runtime) -> None:
    shop = own_runtime.world.customers[0]
    url = f"/api/v1/customers/{shop.customer_id}"
    edited = web.patch(url, json={"credit_limit_paise": 123400, "area": "Test Nagar"}).json()
    assert edited["area"] == "Test Nagar"
    assert own_runtime.world.customer(shop.customer_id).credit_limit_paise == 123400
    assert web.patch(url, json={"sender_tier": "blocked"}).status_code == 200
    assert own_runtime.world.customer(shop.customer_id).sender_tier is SenderTier.BLOCKED
    assert own_runtime.pipeline.handle(inbound(shop.wa_id, "2 peti parle")) == []
    assert web.patch(url, json={}).status_code == 422
    assert web.patch(url, json={"price_list_id": "nope"}).status_code == 422
    assert web.patch("/api/v1/customers/C999", json={"area": "x"}).status_code == 404
    events = web.get("/api/v1/audit", params={"event": "customer_updated"}).json()["items"]
    assert events[0]["payload"]["changed"] == ["area", "credit_limit_paise"]


def test_teach_and_forget_a_phrase(web: WebClient, own_runtime: Runtime) -> None:
    shop = own_runtime.world.customers[0]
    sku = own_runtime.world.catalogue.skus[0]
    url = f"/api/v1/customers/{shop.customer_id}/aliases"
    taught = web.post(url, json={"phrase": "Woh Peela Wala", "sku_id": sku.sku_id})
    assert taught.status_code == 201
    phrase = taught.json()["phrase"]
    assert phrase == "woh peela wala"
    assert own_runtime.world.history(shop.customer_id).learned_aliases[phrase] == sku.sku_id
    listed = web.get(url).json()["items"]
    assert any(a["phrase"] == phrase and a["sku_id"] == sku.sku_id for a in listed)
    assert web.post(url, json={"phrase": "x", "sku_id": "NOPE"}).status_code == 422
    assert web.delete(url, params={"phrase": "woh peela wala"}).json() == {"removed": True}
    assert phrase not in own_runtime.world.history(shop.customer_id).learned_aliases
    assert web.delete(url, params={"phrase": "never said"}).status_code == 404


def test_stock_adjustments(web: WebClient, own_runtime: Runtime) -> None:
    sku = own_runtime.world.catalogue.skus[0]
    before = own_runtime.store.stock_snapshot()[sku.sku_id]
    url = f"/api/v1/stock/{sku.sku_id}/adjust"
    up = web.post(url, json={"delta_pieces": 24, "reason": "count correction"}).json()
    assert up["on_hand_pieces"] == before.on_hand_pieces + 24
    exact = web.post(url, json={"set_on_hand": 500, "reason": "cycle count"}).json()
    assert exact["on_hand_pieces"] == 500
    assert web.post(url, json={"delta_pieces": -501, "reason": "damage"}).status_code == 422
    both = {"delta_pieces": 1, "set_on_hand": 1, "reason": "oops"}
    assert web.post(url, json=both).status_code == 422
    assert (
        web.post("/api/v1/stock/NOPE/adjust", json={"delta_pieces": 1, "reason": "abc"}).status_code
        == 404
    )
    audit = web.get("/api/v1/audit", params={"event": "stock_adjusted"}).json()["items"]
    assert [a["payload"]["after"] for a in audit] == [before.on_hand_pieces + 24, 500]
    assert own_runtime.store.verify_audit_chain()
