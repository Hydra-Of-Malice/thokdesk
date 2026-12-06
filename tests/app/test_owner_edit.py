"""The owner edits an order before approving: change, remove or add lines; the shop confirms."""

from __future__ import annotations

from tests.app.support import WebClient, inbound
from tests.app.test_routes import confirmed_order
from thokdesk.app.runtime import Runtime
from thokdesk.domain.enums import LineStatus, OrderStatus, ReasonCode
from thokdesk.domain.messages import Button


def _edit(client: WebClient, order_id: str, body: dict) -> object:
    return client.post(f"/api/v1/orders/{order_id}/edit", json=body)


def _usable_unit(runtime: Runtime, sku_id: str) -> str:
    sku = runtime.world.catalogue.get(sku_id)
    return "case" if sku.pieces_per_case else "piece"


def test_change_quantity_sends_a_new_read_back(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    line = order.lines[0]
    new_qty = (line.qty_in_unit or 1) + 1
    response = _edit(
        client,
        order.order_id,
        {"version": order.version, "changes": [{"line_no": line.line_no, "qty": str(new_qty)}]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["status"] == "awaiting_customer_confirmation"
    assert any(m["kind"] == "readback" and m["released"] for m in body["messages"])
    stored = runtime.store.get_order(order.order_id)
    assert stored.lines[0].qty_in_unit == new_qty
    assert ReasonCode.OWNER_EDITED in stored.reason_codes
    events = [e["event"] for e in runtime.store.audit_log(order.order_id)]
    assert "owner_edited" in events

    # The shop confirms the new read-back; the order is back in the owner's queue.
    shop = runtime.world.customer(order.customer_id)
    transcript = runtime.webchat.transcript(shop.wa_id)
    confirm = None
    for entry in reversed(transcript):
        for button in entry.as_dict().get("buttons", []) or []:
            if button.get("title", "").lower().startswith(("haan", "yes", "हाँ", "हां")):
                confirm = button
                break
        if confirm:
            break
    assert confirm is not None
    runtime.pipeline.handle(inbound(shop.wa_id, button=Button(**confirm)))
    assert runtime.store.get_order(order.order_id).status is OrderStatus.AWAITING_OWNER_APPROVAL


def test_remove_and_add_lines(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    used = {line.sku_id for line in order.lines}
    extra = next(s for s in runtime.world.catalogue.skus if s.sku_id not in used and s.active)
    body = {
        "version": order.version,
        "changes": [{"line_no": order.lines[0].line_no, "remove": True}],
        "add": [{"sku_id": extra.sku_id, "unit": _usable_unit(runtime, extra.sku_id), "qty": "1"}],
        "note": "shop asked on the phone",
    }
    response = _edit(client, order.order_id, body)
    assert response.status_code == 200, response.text
    stored = runtime.store.get_order(order.order_id)
    assert stored.lines[0].status is LineStatus.REMOVED
    added = stored.lines[-1]
    assert added.sku_id == extra.sku_id
    assert added.match is not None and added.match.confidence == 1.0


def test_refusals(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    url_body = {"version": order.version}
    assert _edit(client, order.order_id, url_body).status_code == 422  # nothing to change
    stale = {"version": order.version - 1, "changes": [{"line_no": 1, "qty": "2"}]}
    assert _edit(client, order.order_id, stale).status_code == 409
    no_line = {"version": order.version, "changes": [{"line_no": 99, "qty": "2"}]}
    assert _edit(client, order.order_id, no_line).status_code == 422
    bad_sku = {"version": order.version, "add": [{"sku_id": "NOPE", "unit": "case", "qty": "1"}]}
    assert _edit(client, order.order_id, bad_sku).status_code == 422
    remove_all = {
        "version": order.version,
        "changes": [{"line_no": line.line_no, "remove": True} for line in order.lines],
    }
    assert _edit(client, order.order_id, remove_all).status_code == 422
    assert _edit(client, "TD-NONE", {"version": 1, "changes": [{"line_no": 1}]}).status_code == 404
    zero = {"version": order.version, "changes": [{"line_no": 1, "qty": "0"}]}
    assert _edit(client, order.order_id, zero).status_code == 422
    assert runtime.store.get_order(order.order_id).version == order.version  # untouched


def test_an_approved_order_cannot_be_edited(client: WebClient, runtime: Runtime) -> None:
    order = confirmed_order(runtime)
    client.post(
        f"/api/v1/orders/{order.order_id}/decision",
        json={"decision": "approve", "version": order.version},
    )
    approved = runtime.store.get_order(order.order_id)
    body = {"version": approved.version, "changes": [{"line_no": 1, "qty": "3"}]}
    assert _edit(client, order.order_id, body).status_code == 422
