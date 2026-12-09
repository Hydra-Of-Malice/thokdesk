"""``/api/v1/kiro/tools``: the read-only MCP tools, run from the website and masked."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.app.support import WebClient, inbound, make_settings
from thokdesk.app import routes_kiro
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime
from thokdesk.mcp_server import READ_ONLY_TOOLS


@pytest.fixture(autouse=True)
def _fresh_rate_limit() -> Iterator[None]:
    routes_kiro._calls.clear()
    yield
    routes_kiro._calls.clear()


@pytest.fixture
def kiro(client: WebClient) -> WebClient:
    """The app calls itself through the test client, as it calls 127.0.0.1 when deployed."""
    client.app.state.kiro_http = client  # type: ignore[attr-defined]
    return client


def test_lists_the_six_tools(kiro: WebClient) -> None:
    body = kiro.get("/api/v1/kiro/tools").json()
    assert body["read_only"] is True
    assert [t["name"] for t in body["tools"]] == list(READ_ONLY_TOOLS)
    by_name = {t["name"]: t for t in body["tools"]}
    assert by_name["get_order"]["parameters"] == [
        {"name": "order_id", "type": "string", "required": True}
    ]
    assert by_name["blocked_replies"]["parameters"][0]["required"] is False
    assert by_name["low_stock"]["parameters"] == []
    assert all(t["description"] for t in body["tools"])


def test_list_waiting_orders_returns_the_queue(kiro: WebClient, runtime: Runtime) -> None:
    results = runtime.pipeline.handle(inbound("919999900007", "3 cases top ramen"))
    order_id = next(r.message.order_id for r in results if r.message.order_id)
    response = kiro.post("/api/v1/kiro/tools/list_waiting_orders")
    assert response.status_code == 200
    body = response.json()
    assert body["tool"] == "list_waiting_orders" and body["masked"] is True
    assert order_id in str(body["result"])


def test_low_stock_returns_only_low_items(kiro: WebClient) -> None:
    body = kiro.post("/api/v1/kiro/tools/low_stock", json={}).json()
    assert "items" in body["result"]
    assert all(item["low"] for item in body["result"]["items"])


def test_a_tool_with_an_argument(kiro: WebClient, runtime: Runtime) -> None:
    results = runtime.pipeline.handle(inbound("919999900007", "3 cases top ramen"))
    order_id = next(r.message.order_id for r in results if r.message.order_id)
    body = kiro.post("/api/v1/kiro/tools/explain_decision", json={"order_id": order_id}).json()
    assert body["result"]["order_id"] == order_id
    assert body["arguments"] == {"order_id": order_id}
    khata = kiro.post("/api/v1/kiro/tools/shop_khata", json={"customer_id": "C007"}).json()
    assert khata["result"]["customer"]["customer_id"] == "C007"


def test_unknown_tool_is_404(kiro: WebClient) -> None:
    assert kiro.post("/api/v1/kiro/tools/approve_order", json={}).status_code == 404


def test_missing_or_unknown_argument_is_422(kiro: WebClient) -> None:
    assert kiro.post("/api/v1/kiro/tools/get_order", json={}).status_code == 422
    assert kiro.post("/api/v1/kiro/tools/low_stock", json={"x": "1"}).status_code == 422
    assert (
        kiro.post("/api/v1/kiro/tools/blocked_replies", json={"limit": "many"}).status_code == 422
    )


def test_an_unknown_record_is_404_with_the_reason(kiro: WebClient) -> None:
    response = kiro.post("/api/v1/kiro/tools/get_order", json={"order_id": "TD-NOPE"})
    assert response.status_code == 404
    assert "Not found" in response.json()["detail"]


def test_phone_numbers_are_masked(kiro: WebClient) -> None:
    raw = kiro.get("/api/v1/customers/C001").text
    assert "919999900001" in raw  # the owner API carries the shop's WhatsApp id
    response = kiro.post("/api/v1/kiro/tools/shop_khata", json={"customer_id": "C001"})
    assert response.status_code == 200
    assert "919999900001" not in response.text
    assert "customer_id" in response.text  # ids stay readable


def test_rate_limit(kiro: WebClient) -> None:
    for _ in range(routes_kiro.RATE_LIMIT):
        assert kiro.post("/api/v1/kiro/tools/low_stock").status_code == 200
    over = kiro.post("/api/v1/kiro/tools/low_stock")
    assert over.status_code == 429
    assert int(over.headers["retry-after"]) >= 1


def test_large_results_are_truncated(kiro: WebClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes_kiro, "MAX_RESULT_CHARS", 50)
    result = kiro.post("/api/v1/kiro/tools/low_stock").json()["result"]
    assert result["truncated"] is True and result["characters"] > 50
    assert len(result["preview"]) <= routes_kiro.PREVIEW_CHARS


def test_same_login_as_the_rest_of_the_api(runtime: Runtime, tmp_path: object) -> None:
    guarded = make_settings(runtime.settings.database_url, owner_dashboard_token="tok-123")
    with WebClient(create_app(guarded, runtime=runtime)) as web:
        assert web.get("/api/v1/kiro/tools").status_code == 401
        assert web.post("/api/v1/kiro/tools/low_stock").status_code == 401
        good = {"Authorization": "Bearer tok-123"}
        response = web.get("/api/v1/kiro/tools", headers=good)
        assert response.status_code == 200
        assert "tok-123" not in response.text
