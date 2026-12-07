"""Credit is checked again when the owner approves, through the real app and owner API.

Two orders from one shop are drafted against the same headroom and both pass. Approving the
first invoices it and uses the headroom; approving the second must then hold it for credit
instead of invoicing it. The owner's existing credit override still gets it approved.
"""

from __future__ import annotations

from typing import Any

from tests.app.support import WebClient, button_for, inbound
from thokdesk.app.demo import order_text, pick_shop
from thokdesk.app.runtime import Runtime
from thokdesk.channels.buttons import sign_button
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import OrderStatus, ReasonCode
from thokdesk.domain.messages import Button, GateResult
from thokdesk.domain.orders import Order
from thokdesk.orders import CREDIT_OVERRIDE_USED, CREDIT_RECHECK_FAILED

R = ReasonCode
CREDIT_CODES = {R.CREDIT_LIMIT_EXCEEDED, R.OVERDUE_INVOICE}


def _send(runtime: Runtime, sender: str, text: str | None = None, **kw: Any) -> list[GateResult]:
    return runtime.pipeline.handle(inbound(sender, text, **kw))


def _newest(runtime: Runtime, shop: Customer) -> Order:
    return max(runtime.store.list_orders(customer_id=shop.customer_id), key=lambda o: o.created_at)


def _confirm(runtime: Runtime, order: Order) -> Order:
    """The shop taps "Haan" on the read-back of ``order``'s current version."""
    token = sign_button(order.order_id, order.version, "confirm", runtime.pipeline.secret)
    shop = runtime.world.customer(order.customer_id)
    _send(runtime, shop.wa_id, button=Button(id=token, title="Haan"))
    confirmed = runtime.store.get_order(order.order_id)
    assert confirmed.status is OrderStatus.AWAITING_OWNER_APPROVAL
    return confirmed


def _decide(client: WebClient, order: Order, decision: str = "approve") -> dict[str, Any]:
    response = client.post(
        f"/api/v1/orders/{order.order_id}/decision",
        json={"decision": decision, "version": order.version},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["settled"] is True
    return body


def _order_invoices(runtime: Runtime, order_id: str) -> list[Any]:
    return [i for i in runtime.store.list_invoices() if i.order_id == order_id]


def _entries(runtime: Runtime, order_id: str, event: str) -> list[dict[str, Any]]:
    return [e for e in runtime.store.audit_log(order_id) if e["event"] == event]


def _outbound(runtime: Runtime, order_id: str, kind: str) -> list[dict[str, Any]]:
    return [
        e["payload"]
        for e in _entries(runtime, order_id, "outbound")
        if e["payload"]["kind"] == kind and e["payload"]["released"]
    ]


def test_second_approval_on_spent_headroom_is_held_then_overridden(
    client: WebClient, runtime: Runtime
) -> None:
    shop = pick_shop(runtime)
    item = order_text(runtime, shop).split(", ")[0]

    # First order: drafted, read back and confirmed by the shop.
    _send(runtime, shop.wa_id, item)
    first = _newest(runtime, shop)
    assert first.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION, first.reason_codes
    value = first.subtotal_paise
    assert value > 0

    # The owner sets a limit that fits one such order on top of what the shop owes, not two.
    outstanding = runtime.pipeline.ledger(shop).outstanding_paise
    limit = outstanding + value + value // 2
    response = client.put(
        f"/api/v1/customers/{shop.customer_id}/credit",
        json={"credit_limit_paise": limit, "credit_days": shop.credit_days},
    )
    assert response.status_code == 200, response.text
    shop = runtime.world.customer(shop.customer_id)
    assert shop.credit_limit_paise == limit
    first = _confirm(runtime, first)

    # Second order, the same items again: the shop says it is a new order. Its draft is checked
    # against the same headroom (the first is not invoiced yet), so it passes too.
    results = _send(runtime, shop.wa_id, item)
    second = _newest(runtime, shop)
    assert second.order_id != first.order_id
    if second.status is OrderStatus.NEEDS_CLARIFICATION:  # "Naya order?"
        _send(runtime, shop.wa_id, button=button_for(results, shop.wa_id, index=0))
        second = runtime.store.get_order(second.order_id)
    assert second.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION, second.reason_codes
    assert second.subtotal_paise == value
    assert not CREDIT_CODES.intersection(second.reason_codes)
    second = _confirm(runtime, second)
    assert {o.order_id for o in runtime.store.list_orders(OrderStatus.AWAITING_OWNER_APPROVAL)} >= {
        first.order_id,
        second.order_id,
    }

    # Approving the first invoices it and uses most of the headroom.
    body = _decide(client, first)
    assert body["summary"]["status"] == "approved"
    assert len(_order_invoices(runtime, first.order_id)) == 1
    assert not _entries(runtime, first.order_id, CREDIT_RECHECK_FAILED)
    reserved_before = runtime.store.stock_snapshot()

    # Approving the second is refused by the recheck: held for credit, nothing invoiced.
    body = _decide(client, second)
    assert body["previous_status"] == "awaiting_owner_approval"
    assert body["summary"]["status"] == "held"
    held = runtime.store.get_order(second.order_id)
    assert held.status is OrderStatus.HELD
    assert held.version == second.version + 1
    assert R.CREDIT_LIMIT_EXCEEDED in held.reason_codes
    assert R.OWNER_APPROVED not in held.reason_codes
    assert _order_invoices(runtime, second.order_id) == []
    assert runtime.pipeline.ledger(shop).outstanding_paise == outstanding + value

    (recheck,) = _entries(runtime, second.order_id, CREDIT_RECHECK_FAILED)
    payload = recheck["payload"]
    assert payload["reasons"] == [R.CREDIT_LIMIT_EXCEEDED.value]
    assert payload["outstanding_before_paise"] == outstanding + value
    assert payload["outstanding_after_paise"] == outstanding + 2 * value
    assert payload["credit_limit_paise"] == limit
    assert payload["order_value_paise"] == value
    assert payload["from_status"] == "awaiting_owner_approval"
    assert payload["explanation"] and "Credit limit exceeded" in payload["explanation"][0]
    assert not _entries(runtime, second.order_id, "owner_approved")
    assert not _entries(runtime, second.order_id, "invoice_issued")

    # A held order keeps no stock, as on a hold at draft time.
    after = runtime.store.stock_snapshot()
    released = sum(b.reserved_pieces - after[s].reserved_pieces for s, b in reserved_before.items())
    assert released == sum(line.filled_pieces for line in second.lines)

    # The shop got the usual hold notice through the gate; the owner a card and a note.
    assert _outbound(runtime, second.order_id, "hold_notice")
    assert _outbound(runtime, second.order_id, "owner_card")
    notes = [p["text"] for p in _outbound(runtime, second.order_id, "info") if p["owner"]]
    assert any("checked again at approval" in text for text in notes)
    assert _outbound(runtime, second.order_id, "confirmation") == []

    # In the owner's queue it is a credit hold with the usual override.
    queue = client.get("/api/v1/queue").json()["items"]
    row = next(r for r in queue if r["order_id"] == second.order_id)
    assert row["status"] == "held"
    assert {a["label"] for a in row["actions"]} == {"Override hold", "Reject"}

    # The owner overrides the hold: the shop confirms the read-back again, then the owner's
    # approval goes through on the recorded override and says so in the audit log.
    body = _decide(client, held)
    assert body["summary"]["status"] == "awaiting_customer_confirmation"
    assert _entries(runtime, second.order_id, "owner_override")
    reopened = _confirm(runtime, runtime.store.get_order(second.order_id))
    body = _decide(client, reopened)
    assert body["summary"]["status"] == "approved"
    approved = runtime.store.get_order(second.order_id)
    assert R.OWNER_APPROVED in approved.reason_codes
    assert len(_order_invoices(runtime, second.order_id)) == 1
    (used,) = _entries(runtime, second.order_id, CREDIT_OVERRIDE_USED)
    assert used["payload"]["reasons"] == [R.CREDIT_LIMIT_EXCEEDED.value]
    assert used["payload"]["outstanding_after_paise"] == outstanding + 2 * value
    assert used["payload"]["reason"] == R.OWNER_CREDIT_OVERRIDE.value
    assert len(_entries(runtime, second.order_id, CREDIT_RECHECK_FAILED)) == 1
    assert _outbound(runtime, second.order_id, "confirmation")
    assert runtime.pipeline.ledger(shop).outstanding_paise == outstanding + 2 * value
    assert runtime.store.verify_audit_chain()


def test_approval_within_headroom_records_no_recheck_event(
    client: WebClient, runtime: Runtime
) -> None:
    shop = pick_shop(runtime)
    _send(runtime, shop.wa_id, order_text(runtime, shop))
    order = _confirm(runtime, _newest(runtime, shop))
    assert _decide(client, order)["summary"]["status"] == "approved"
    events = {e["event"] for e in runtime.store.audit_log(order.order_id)}
    assert {"owner_approved", "invoice_issued"} <= events
    assert not {CREDIT_RECHECK_FAILED, CREDIT_OVERRIDE_USED} & events
