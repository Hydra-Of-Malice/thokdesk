"""JSON API owner side: queue, decisions, kill switch, blocked replies, stats, audit, events."""

from __future__ import annotations

import json
from datetime import datetime

from tests.app.support import WebClient
from tests.app.test_routes import confirmed_order
from thokdesk.app.runtime import Runtime
from thokdesk.domain.enums import OrderStatus


def test_queue_lists_the_waiting_order_with_actions(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    body = client.get("/api/v1/queue").json()
    row = next(r for r in body["items"] if r["order_id"] == order.order_id)
    assert {(a["decision"], a["target"]) for a in row["actions"]} == {
        ("approve", "order"),
        ("reject", "order"),
    }


def test_approve_through_the_api(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    response = client.post(
        f"/api/v1/orders/{order.order_id}/decision",
        json={"decision": "approve", "version": order.version},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["settled"] is True
    assert body["previous_status"] == "awaiting_owner_approval"
    assert body["summary"]["status"] == "approved"
    assert runtime.store.get_order(order.order_id).status is OrderStatus.APPROVED
    # The same decision on the old version is now stale.
    again = client.post(
        f"/api/v1/orders/{order.order_id}/decision",
        json={"decision": "approve", "version": order.version},
    )
    assert again.status_code == 409


def test_reject_and_refusals(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    url = f"/api/v1/orders/{order.order_id}/decision"
    assert client.post(url, json={"decision": "maybe", "version": 1}).status_code == 422
    wrong_target = {"decision": "approve", "version": order.version, "target": "price"}
    assert client.post(url, json=wrong_target).status_code == 422
    assert (
        client.post(
            "/api/v1/orders/TD-NONE/decision", json={"decision": "approve", "version": 1}
        ).status_code
        == 404
    )
    response = client.post(url, json={"decision": "reject", "version": order.version})
    assert response.status_code == 200
    assert runtime.store.get_order(order.order_id).status is OrderStatus.REJECTED


def test_kill_switch(client: WebClient, runtime: Runtime) -> None:
    assert client.post("/api/v1/kill-switch", json={"on": True}).json() == {"kill_switch": True}
    assert runtime.pipeline.kill_switch is True
    assert client.post("/api/v1/kill-switch", json={"on": False}).json() == {"kill_switch": False}
    events = client.get("/api/v1/audit", params={"event": "kill_switch"}).json()["items"]
    assert len(events) == 2


def test_blocked_and_stats(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    client.post(
        f"/api/v1/orders/{order.order_id}/decision",
        json={"decision": "approve", "version": order.version},
    )
    assert isinstance(client.get("/api/v1/outbound/blocked").json()["items"], list)
    stats = client.get("/api/v1/stats", params={"days": 3}).json()
    assert stats["orders"]["total"] >= 1
    assert stats["orders"]["by_status"]["approved"] == 1
    assert (
        stats["value"]["approved"]["paise"]
        == runtime.store.get_order(order.order_id).subtotal_paise
    )
    assert len(stats["per_day"]) == 3
    assert sum(d["approved"] for d in stats["per_day"]) == 1
    assert stats["top_skus"] and stats["top_shops"][0]["customer_id"] == order.customer_id
    assert 0 <= stats["lines"]["coverage"] <= 1
    assert client.get("/api/v1/stats", params={"days": 0}).status_code == 422


def test_stats_last_order_at(client: WebClient, runtime: Runtime) -> None:
    assert client.get("/api/v1/stats").json()["last_order_at"] is None
    order = confirmed_order(runtime)
    stored = runtime.store.get_order(order.order_id)
    last = client.get("/api/v1/stats").json()["last_order_at"]
    assert datetime.fromisoformat(last) == stored.created_at


def test_audit_polling(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    first = client.get("/api/v1/audit", params={"limit": 2}).json()
    assert len(first["items"]) == 2
    rest = client.get("/api/v1/audit", params={"after": first["next"]}).json()
    assert all(item["seq"] > first["next"] for item in rest["items"])
    mine = client.get("/api/v1/audit", params={"order_id": order.order_id}).json()["items"]
    assert mine and all(item["order_id"] == order.order_id for item in mine)


def test_event_stream_replays_after_a_cursor(client: WebClient, runtime: Runtime) -> None:
    confirmed_order(runtime)
    head = runtime.store.audit_head()
    events: list[tuple[str, dict]] = []
    with client.stream(
        "GET", "/api/v1/events", params={"after": head - 2, "timeout": 1.5}
    ) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        name = None
        for line in response.iter_lines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: ") and name:
                events.append((name, json.loads(line.removeprefix("data: "))))
    names = [n for n, _ in events]
    assert names[0] == "ready" and names[-1] == "bye"
    audits = [d for n, d in events if n == "audit"]
    assert [a["seq"] for a in audits] == [head - 1, head]


def test_dispatched_orders_still_count_as_booked(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    client.post(
        f"/api/v1/orders/{order.order_id}/decision",
        json={"decision": "approve", "version": order.version},
    )
    assert client.post(f"/api/v1/orders/{order.order_id}/dispatch", json={}).status_code == 200
    stats = client.get("/api/v1/stats").json()
    assert stats["orders"]["booked"] == 1
    assert stats["value"]["approved"]["paise"] == order.subtotal_paise
    assert stats["orders"]["approval_rate"] == 1.0
