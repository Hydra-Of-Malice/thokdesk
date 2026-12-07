"""The JSON API under /api/v1: auth, CORS, orders, customers, catalogue, stock."""

from __future__ import annotations

from typing import Any

from tests.app.support import WebClient, make_settings
from tests.app.test_routes import confirmed_order
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime
from thokdesk.domain.enums import OrderStatus


def test_meta(client: WebClient, runtime: Runtime) -> None:
    body = client.get("/api/v1/meta").json()
    assert body["distributor"] == runtime.world.distributor_name
    assert "approved" in body["order_statuses"]
    assert body["categories"]


def test_bearer_token_and_cors(runtime: Runtime, tmp_path: Any) -> None:
    guarded = make_settings(
        f"sqlite:///{(tmp_path / 'g.db').as_posix()}",
        owner_dashboard_token="tok-123",
        cors_allow_origins="https://desk.example.com",
    )
    with WebClient(create_app(guarded, runtime=runtime)) as web:
        plain = web.get("/api/v1/meta")
        assert plain.status_code == 401
        assert plain.headers["www-authenticate"].startswith("Basic")
        bad = {"Authorization": "Bearer nope"}
        refused = web.get("/api/v1/meta", headers=bad)
        assert refused.status_code == 401
        # A frontend draws its own sign-in form, so no Basic challenge for Bearer callers.
        assert "www-authenticate" not in refused.headers
        empty = web.get("/api/v1/meta", headers={"Authorization": "Bearer"})
        assert empty.status_code == 401
        assert "www-authenticate" not in empty.headers
        good = {"Authorization": "Bearer tok-123"}
        assert web.get("/api/v1/meta", headers=good).status_code == 200
        preflight = web.options(
            "/api/v1/orders",
            headers={
                "Origin": "https://desk.example.com",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization",
            },
        )
        assert preflight.headers["access-control-allow-origin"] == "https://desk.example.com"
        other = web.options(
            "/api/v1/orders",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in other.headers


def test_openapi_schema_lists_the_api(client: WebClient) -> None:
    paths = client.get("/api/openapi.json").json()["paths"]
    assert "/api/v1/orders" in paths
    assert "/api/v1/catalogue/{sku_id}" in paths


def test_orders_list_detail_and_versions(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    listing = client.get("/api/v1/orders").json()
    assert listing["total"] >= 1
    row = next(r for r in listing["items"] if r["order_id"] == order.order_id)
    assert row["status"] == "awaiting_owner_approval"
    assert row["subtotal"]["paise"] == order.subtotal_paise
    assert row["subtotal"]["display"].startswith("₹")

    waiting = client.get("/api/v1/orders", params={"status": "awaiting_owner_approval"}).json()
    assert [r["order_id"] for r in waiting["items"]] == [order.order_id]
    both = client.get(
        "/api/v1/orders", params={"status": "approved,awaiting_owner_approval"}
    ).json()
    assert both["total"] == 1
    assert client.get("/api/v1/orders", params={"status": "bogus"}).status_code == 422
    mine = client.get("/api/v1/orders", params={"customer_id": order.customer_id}).json()
    assert mine["total"] >= 1
    assert client.get("/api/v1/orders", params={"customer_id": "NOPE"}).json()["total"] == 0
    paged = client.get("/api/v1/orders", params={"limit": 1, "offset": 5}).json()
    assert paged["items"] == []

    detail = client.get(f"/api/v1/orders/{order.order_id}").json()
    assert detail["order"]["order_id"] == order.order_id
    assert {a["route"] for a in detail["view"]["actions"]} == {"approve", "reject"}
    assert any(e["event"] for e in detail["audit"])

    versions = client.get(f"/api/v1/orders/{order.order_id}/versions").json()["versions"]
    assert [v["version"] for v in versions] == sorted(v["version"] for v in versions)
    assert versions[-1]["status"] == OrderStatus.AWAITING_OWNER_APPROVAL.value

    assert client.get("/api/v1/orders/TD-NONE").status_code == 404
    assert client.get("/api/v1/orders/TD-NONE/versions").status_code == 404


def test_customers(client: WebClient, runtime: Runtime) -> None:
    listing = client.get("/api/v1/customers").json()
    assert listing["total"] == len(runtime.world.customers)
    first = runtime.world.customers[0]
    found = client.get("/api/v1/customers", params={"q": first.shop_name[:5]}).json()
    assert first.customer_id in {c["customer_id"] for c in found["items"]}
    overdue = client.get("/api/v1/customers", params={"overdue_only": True}).json()
    assert all(c["overdue"]["paise"] > 0 for c in overdue["items"])

    detail = client.get(f"/api/v1/customers/{first.customer_id}").json()
    assert detail["customer"]["shop_name"] == first.shop_name
    ledger = detail["ledger"]
    assert ledger["credit_limit"]["paise"] == first.credit_limit_paise
    assert ledger["headroom"]["paise"] == max(
        0, first.credit_limit_paise - ledger["outstanding"]["paise"]
    )
    assert isinstance(detail["usual_items"], list)
    assert client.get("/api/v1/customers/NOPE").status_code == 404


def test_catalogue_and_stock(client: WebClient, runtime: Runtime) -> None:
    skus = runtime.world.catalogue.skus
    listing = client.get("/api/v1/catalogue", params={"limit": 200}).json()
    assert listing["total"] == len(skus)
    sku = skus[0]
    hit = client.get("/api/v1/catalogue", params={"q": sku.brand}).json()
    assert sku.sku_id in {s["sku_id"] for s in hit["items"]}
    by_cat = client.get("/api/v1/catalogue", params={"category": sku.category}).json()
    assert all(s["category"] == sku.category for s in by_cat["items"])

    detail = client.get(f"/api/v1/catalogue/{sku.sku_id}").json()
    assert detail["mrp"]["paise"] == sku.mrp_paise
    assert detail["prices"]
    assert "landed_cost" not in str(detail) and "floor" not in str(detail)
    assert client.get("/api/v1/catalogue/NOPE").status_code == 404

    stock = client.get("/api/v1/stock").json()
    assert stock["total"] == len(skus)
    low = client.get("/api/v1/stock", params={"low_only": True}).json()
    assert all(row["low"] for row in low["items"])
