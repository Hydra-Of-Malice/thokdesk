"""Owner sales insights, including the live approval path with offline storage."""

from __future__ import annotations

from datetime import date

import pytest

from tests.app.support import WebClient
from tests.app.test_routes import confirmed_order
from thokdesk.app import runtime as runtime_module
from thokdesk.app.demo import demo_settings
from thokdesk.app.runtime import Runtime
from thokdesk.channels.buttons import sign_button
from thokdesk.domain.enums import OrderStatus
from thokdesk.domain.orders import Order
from thokdesk.graph import MemoryGraph, resync
from thokdesk.pricing import format_inr

_URL = "/api/v1/insights"


def test_insights_routes(client: WebClient, runtime: Runtime) -> None:
    """All four read routes expose the seed graph and support a full refresh."""
    history = runtime.world.histories[0]
    sku_id = next(iter(history.items))
    together = client.get(f"{_URL}/together/{sku_id}")
    assert together.status_code == 200
    assert together.json()["sku_id"] == sku_id
    assert together.json()["items"]
    assert all(row["lift"] > 0 and row["sku_id"] != sku_id for row in together.json()["items"])

    recs = client.get(f"{_URL}/recommendations/{history.customer_id}")
    assert recs.status_code == 200
    assert recs.json()["customer_id"] == history.customer_id
    assert all(row["sku_id"] not in history.items and row["reason"] for row in recs.json()["items"])

    dormant = client.get(f"{_URL}/dormant", params={"days": 2})
    assert dormant.status_code == 200
    assert dormant.json()["as_of"] == runtime.world.today.isoformat()
    assert dormant.json()["items"]
    for row in dormant.json()["items"]:
        assert (runtime.world.today - date.fromisoformat(row["last_on"])).days >= 2
        assert row["usual_items"]

    area = runtime.world.customer(history.customer_id).area
    for by in ("brand", "category"):
        response = client.get(f"{_URL}/share", params={"by": by, "area": area})
        assert response.status_code == 200
        rows = response.json()["items"]
        assert sum(row["share"] for row in rows) == pytest.approx(1.0)
        for row in rows:
            assert row["area"] == area
            assert row["value"]["display"] == format_inr(row["value"]["paise"])

    graph = runtime.graph
    response = client.post(f"{_URL}/resync")
    assert response.status_code == 200
    assert response.json() == {
        "shops": len(runtime.world.customers),
        "skus": len(runtime.world.catalogue.skus),
        "purchases": sum(len(h.items) for h in runtime.world.histories),
    }
    assert runtime.graph is graph
    assert isinstance(graph, MemoryGraph)


def test_insights_validation_and_owner_auth(
    client: WebClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protect reads and resync, and validate IDs and query options."""
    monkeypatch.setattr(runtime.settings, "owner_dashboard_token", "secret")
    assert client.get(f"{_URL}/dormant").status_code == 401
    assert client.post(f"{_URL}/resync").status_code == 401
    headers = {"Authorization": "Bearer secret"}
    assert client.get(f"{_URL}/together/missing", headers=headers).status_code == 404
    assert client.get(f"{_URL}/recommendations/missing", headers=headers).status_code == 404
    assert client.get(f"{_URL}/dormant?days=0", headers=headers).status_code == 422
    assert client.get(f"{_URL}/share?by=other", headers=headers).status_code == 422
    assert client.get(f"{_URL}/dormant", headers=headers).status_code == 200
    assert client.post(f"{_URL}/resync", headers=headers).status_code == 200


def test_runtime_selects_neo4j_lazily(
    client: WebClient, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Configure one graph on demand and keep the scripted demo offline."""
    uri = "bolt://127.0.0.1:1"
    monkeypatch.setenv("NEO4J_URI", uri)
    assert demo_settings().neo4j_uri == ""
    monkeypatch.setattr(runtime.settings, "neo4j_uri", uri)
    monkeypatch.setattr(runtime.settings, "neo4j_user", "owner")
    monkeypatch.setattr(runtime.settings, "neo4j_password", "test-password")
    monkeypatch.setattr(runtime.settings, "neo4j_database", "test-db")
    calls = []

    def connect(uri: str, *, user: str, password: str, database: str) -> MemoryGraph:
        calls.append((uri, user, password, database))
        return MemoryGraph()

    monkeypatch.setattr(runtime_module, "Neo4jGraph", connect)
    assert client.get(f"{_URL}/dormant").status_code == 503
    assert calls == []

    monkeypatch.setattr(runtime.settings, "owner_dashboard_token", "secret")
    headers = {"Authorization": "Bearer secret"}
    assert client.get(f"{_URL}/dormant", headers=headers).status_code == 200
    assert client.post(f"{_URL}/resync", headers=headers).status_code == 200
    assert calls == [(uri, "owner", "test-password", "test-db")]


@pytest.mark.parametrize("initialized", [False, True])
def test_approval_updates_insights(client: WebClient, runtime: Runtime, initialized: bool) -> None:
    """Index approval totals on both a cold and an already initialized graph."""
    order = confirmed_order(runtime)
    area = runtime.world.customer(order.customer_id).area

    def sales() -> int:
        result = client.get(f"{_URL}/share", params={"by": "brand", "area": area})
        assert result.status_code == 200
        return sum(row["value"]["paise"] for row in result.json()["items"])

    if initialized:
        before = sales()
    else:
        seed = resync(MemoryGraph(), runtime.world, runtime.store)
        shops_in_area = {shop.customer_id for shop in seed.shops if shop.area == area}
        before = sum(row.value_paise for row in seed.purchases if row.customer_id in shops_in_area)
    _approve(client, runtime, order)
    after = sales()
    assert after - before == order.subtotal_paise
    graph_after = runtime.graph.snapshot()
    approved = runtime.store.get_order(order.order_id)
    assert approved is not None
    runtime.sync_approved_order(approved)
    assert set(runtime.graph.snapshot().purchases) == set(graph_after.purchases)
    assert client.post(f"{_URL}/resync").status_code == 200
    assert sales() == after


def test_graph_failure_does_not_stop_approval(
    client: WebClient,
    runtime: Runtime,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unavailable graph leaves the order approved and the shop gets its reply."""
    order = confirmed_order(runtime)
    shop = runtime.world.customer(order.customer_id)
    previous = runtime.webchat.transcript(shop.wa_id)[-1].seq
    graph = runtime.graph

    def unavailable(*_args: object) -> None:
        raise RuntimeError("graph unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(graph, "replace_purchases", unavailable)
        patch.setattr(graph, "snapshot", unavailable)
        _approve(client, runtime, order)
        assert client.get(f"{_URL}/dormant").status_code == 503

    assert "purchase graph update failed" in caplog.text
    assert runtime.webchat.transcript(shop.wa_id, after=previous)[-1].order_id == order.order_id
    assert client.post(f"{_URL}/resync").status_code == 200


def _approve(client: WebClient, runtime: Runtime, order: Order) -> None:
    token = sign_button(order.order_id, order.version, "approve", runtime.pipeline.secret)
    response = client.post(
        f"/owner/orders/{order.order_id}/approve",
        data={"token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert runtime.worker.wait_idle(5)
    assert runtime.store.get_order(order.order_id).status is OrderStatus.APPROVED
