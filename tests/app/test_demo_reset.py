"""POST /api/v1/demo/reset: off without DEMO_RESET_TOKEN, needs that token, closes open orders
and restores seed stock, and leaves booked orders and invoices alone."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.app.support import WebClient, button_for, inbound
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings
from thokdesk.domain.enums import OrderStatus
from thokdesk.domain.world import World

TOKEN = "reset-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def rt(settings: Settings, world: World) -> Iterator[Runtime]:
    runtime = build_runtime(
        settings.model_copy(update={"demo_reset_token": TOKEN}), world=world, whatsapp=None
    )
    yield runtime
    runtime.store.close()


def order_of(rt: Runtime, sender: str, text: str) -> str:
    results = rt.pipeline.handle(inbound(sender, text))
    return next(r.message.order_id for r in results if r.message.order_id)


def test_the_route_is_absent_without_a_token(client: WebClient) -> None:
    assert client.post("/api/v1/demo/reset", headers=AUTH).status_code == 404


def test_the_route_needs_the_reset_token(rt: Runtime) -> None:
    with WebClient(create_app(rt.settings, runtime=rt)) as web:
        assert web.post("/api/v1/demo/reset").status_code == 401
        bad = {"Authorization": "Bearer nope"}
        assert web.post("/api/v1/demo/reset", headers=bad).status_code == 401


def test_reset_closes_open_orders_and_restores_seed_stock(rt: Runtime) -> None:
    seed = {level.sku_id: level for level in rt.world.stock}
    # One booked order (approved and invoiced), one waiting for the shop, one on credit hold.
    shop = "919999900024"
    results = rt.pipeline.handle(inbound(shop, "lifebuoy 10 wala 1 peti"))
    confirmed = rt.pipeline.handle(inbound(shop, button=button_for(results, shop)))
    rt.pipeline.handle(inbound(rt.owner_id, button=button_for(confirmed, rt.owner_id)))
    booked = next(r.message.order_id for r in results if r.message.order_id)
    waiting = order_of(rt, "919999900022", "टॉप रामेन 1 पेटी")
    held = order_of(rt, "919999900007", "3 cases top ramen, 5 inners dairymilk 20")
    assert rt.store.get_order(booked).status is OrderStatus.APPROVED
    invoices = rt.store.list_invoices(customer_id="C024")
    assert rt.store.stock_snapshot() != {k: v for k, v in seed.items()}

    with WebClient(create_app(rt.settings, runtime=rt)) as web:
        response = web.post("/api/v1/demo/reset", headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["expired"] == [waiting] and body["cancelled"] == [held]

    assert rt.store.get_order(waiting).status is OrderStatus.EXPIRED
    assert rt.store.get_order(held).status is OrderStatus.CANCELLED
    assert rt.store.get_order(booked).status is OrderStatus.APPROVED
    assert rt.store.list_invoices(customer_id="C024") == invoices
    stock = rt.store.stock_snapshot()
    assert all(
        (stock[k].on_hand_pieces, stock[k].reserved_pieces) == (v.on_hand_pieces, v.reserved_pieces)
        for k, v in seed.items()
    )
    assert [e["event"] for e in rt.store.audit_log()][-1] == "demo_reset"
