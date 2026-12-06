"""Fulfilment and the owner's live ledger through the normal application entry points."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date

from tests.app.support import WebClient, inbound
from tests.app.test_routes import confirmed_order
from thokdesk.app.demo import order_text, pick_shop
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.channels.buttons import sign_button
from thokdesk.domain.enums import OrderStatus, ReasonCode
from thokdesk.domain.messages import Button
from thokdesk.domain.orders import Order


def _approve(runtime: Runtime, order: Order) -> Order:
    token = sign_button(order.order_id, order.version, "approve", runtime.pipeline.secret)
    runtime.pipeline.handle(inbound(runtime.owner_id, button=Button(id=token, title="Approve")))
    approved = runtime.store.get_order(order.order_id)
    assert approved.status is OrderStatus.APPROVED
    return approved


def _receipt(runtime: Runtime, amount: int, reference: str = "UTR-451") -> dict[str, str | int]:
    return {
        "amount_paise": amount,
        "mode": "upi",
        "reference": reference,
        "received_on": runtime.world.today.isoformat(),
    }


def test_approval_invoices_filled_order(client: WebClient, runtime: Runtime) -> None:
    """Approval immediately adds the confirmed total to the shop's credit balance."""
    order = confirmed_order(runtime)
    shop = runtime.world.customer(order.customer_id)
    before = runtime.pipeline.ledger(shop).outstanding_paise
    assert (
        client.get("/api/v1/invoices", params={"customer_id": shop.customer_id}).status_code == 200
    )

    _approve(runtime, order)

    assert runtime.pipeline.ledger(shop).outstanding_paise == before + order.subtotal_paise
    items = client.get(
        "/api/v1/invoices", params={"customer_id": shop.customer_id, "status": "open"}
    ).json()["items"]
    invoice_id = next(i["invoice_id"] for i in items if i["order_id"] == order.order_id)
    detail = client.get(f"/api/v1/invoices/{invoice_id}").json()
    assert detail["issued_on"] == runtime.world.today.isoformat()
    assert (date.fromisoformat(detail["due_on"]) - runtime.world.today).days == (shop.credit_days)
    assert detail["total"]["paise"] == order.subtotal_paise
    assert sum(line["total"]["paise"] for line in detail["lines"]) == order.subtotal_paise
    for name in ("taxable", "cgst", "sgst", "igst"):
        assert detail[name]["paise"] == sum(line[name]["paise"] for line in detail["lines"])
    assert detail["total"]["paise"] == sum(
        detail[name]["paise"] for name in ("taxable", "cgst", "sgst", "igst")
    )
    assert client.get("/api/v1/invoices/missing").status_code == 404
    assert "invoice_issued" in [e["event"] for e in runtime.store.audit_log(order.order_id)]


def test_dispatch_consumes_reservations_once(client: WebClient, runtime: Runtime) -> None:
    """Dispatch updates stock and the order together, then sends a gated shop reply."""
    pending = confirmed_order(runtime)
    path = f"/api/v1/orders/{pending.order_id}"
    assert client.post(f"{path}/dispatch", json={}).status_code == 409
    approved = _approve(runtime, pending)
    before = runtime.store.stock_snapshot()
    wanted = {line.sku_id: line.filled_pieces for line in approved.lines if line.filled_pieces}
    assert client.post(f"{path}/deliver", json={}).status_code == 409

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(
            pool.map(lambda _: client.post(f"{path}/dispatch", json={}).status_code, range(2))
        )
    assert sorted(statuses) == [200, 409]
    after = runtime.store.stock_snapshot()
    for sku, count in wanted.items():
        assert after[sku].on_hand_pieces == before[sku].on_hand_pieces - count
        assert after[sku].reserved_pieces == before[sku].reserved_pieces - count
        assert after[sku].available_pieces == before[sku].available_pieces
    assert client.post(f"{path}/deliver", json={}).json()["status"] == "delivered"
    assert client.post(f"{path}/deliver", json={}).status_code == 409
    assert client.post(f"{path}/dispatch", json={}).status_code == 409
    assert runtime.store.stock_snapshot() == after
    entries = runtime.store.audit_log(pending.order_id)
    assert [e["event"] for e in entries].count("order_dispatched") == 1
    assert [e["event"] for e in entries].count("order_delivered") == 1
    assert any(
        e["event"] == "outbound" and e["payload"]["kind"] == "dispatch" and e["payload"]["released"]
        for e in entries
    )
    assert any(
        e["event"] == "outbound" and e["payload"]["kind"] == "delivery" and e["payload"]["released"]
        for e in entries
    )
    assert runtime.store.verify_audit_chain()


def test_payment_clears_seed_overdue_hold(client: WebClient, runtime: Runtime) -> None:
    """Paying overdue invoices lifts the hold on the next order and survives restart."""
    shop = next(
        c
        for c in runtime.world.customers
        if c.sender_tier.value == "known"
        and runtime.pipeline.ledger(c).oldest_overdue_days > 7
        and c.credit_limit_paise > 1_000_000
    )
    ledger = runtime.pipeline.ledger(shop)
    text = order_text(runtime, pick_shop(runtime))
    runtime.pipeline.handle(inbound(shop.wa_id, text))
    held = runtime.store.list_orders(customer_id=shop.customer_id)[0]
    assert ReasonCode.OVERDUE_INVOICE in held.reason_codes
    body = {"customer_id": shop.customer_id, **_receipt(runtime, ledger.outstanding_paise)}
    response = client.post("/api/v1/payments", json=body)
    assert response.status_code == 201, response.text
    assert response.json()["unallocated"]["paise"] == 0
    assert runtime.pipeline.ledger(shop).outstanding_paise == 0
    assert client.get(
        "/api/v1/invoices", params={"customer_id": shop.customer_id, "status": "paid"}
    ).json()["items"]
    runtime.pipeline.handle(inbound(shop.wa_id, order_text(runtime, shop)))
    latest = runtime.store.list_orders(customer_id=shop.customer_id)[0]
    assert latest.order_id != held.order_id
    assert ReasonCode.OVERDUE_INVOICE not in latest.reason_codes
    assert latest.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
    restarted = build_runtime(runtime.settings, world=runtime.world)
    try:
        assert restarted.pipeline.ledger(shop).outstanding_paise == 0
    finally:
        restarted.store.close()


def test_claim_confirm_or_reject(client: WebClient, runtime: Runtime) -> None:
    """Shop messages create pending evidence and only owner confirmation posts payment."""
    order = _approve(runtime, confirmed_order(runtime))
    shop = runtime.world.customer(order.customer_id)
    before = runtime.pipeline.ledger(shop).outstanding_paise
    first = inbound(shop.wa_id, "payment kar diya UTR 451", message_id="test-payment")
    runtime.pipeline.handle(first)
    runtime.pipeline.handle(first, already_claimed=True)
    claims = client.get("/api/v1/payment-claims").json()["items"]
    assert len(claims) == 1
    claim = claims[0]
    assert claim["status"] == "pending"
    assert claim["customer_id"] == shop.customer_id
    assert claim["text"] == "payment kar diya UTR 451"
    assert runtime.pipeline.ledger(shop).outstanding_paise == before
    path = f"/api/v1/payment-claims/{claim['claim_id']}"
    assert client.post(f"{path}/confirm", json={}).status_code == 422
    receipt = _receipt(runtime, 100)
    done = client.post(f"{path}/confirm", json=receipt)
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "confirmed"
    assert runtime.pipeline.ledger(shop).outstanding_paise == before - 100
    assert client.post(f"{path}/confirm", json=receipt).status_code == 409

    runtime.pipeline.handle(inbound(shop.wa_id, "payment kar diya UTR 452"))
    claims = client.get("/api/v1/payment-claims").json()["items"]
    pending = next(c for c in claims if c["status"] == "pending")
    other = f"/api/v1/payment-claims/{pending['claim_id']}"
    assert (
        client.post(f"{other}/reject", json={"note": "No matching receipt"}).json()["status"]
        == "rejected"
    )
    assert client.post(f"{other}/confirm", json=receipt).status_code == 409
    items = client.get("/api/v1/payments", params={"customer_id": shop.customer_id}).json()["items"]
    assert [p["payment_id"] for p in items] == [done.json()["payment_id"]]
    assert {e["event"] for e in runtime.store.audit_log()} >= {
        "payment_claim",
        "payment_claim_confirmed",
        "payment_claim_rejected",
        "payment_recorded",
    }


def test_stale_version_and_kill_switch(client: WebClient, runtime: Runtime) -> None:
    """Owner version checks and the customer kill switch apply on the dispatch route."""
    approved = _approve(runtime, confirmed_order(runtime))
    path = f"/api/v1/orders/{approved.order_id}/dispatch"
    assert client.post(path, json={"expected_version": approved.version - 1}).status_code == 409
    assert client.post("/api/v1/orders/missing/dispatch", json={}).status_code == 404
    runtime.pipeline.set_kill_switch(True, actor="test")
    assert client.post(path, json={"expected_version": approved.version}).status_code == 200
    released = [
        entry["payload"]["released"]
        for entry in runtime.store.audit_log(approved.order_id)
        if entry["event"] == "outbound" and entry["payload"]["kind"] == "dispatch"
    ]
    assert released == [False]


def test_ledger_routes_require_owner(runtime: Runtime) -> None:
    """Ledger reads and mutations honor the same owner authentication as the existing API."""
    guarded = runtime.settings.model_copy(update={"owner_dashboard_token": "ledger-secret"})
    with WebClient(create_app(guarded, runtime=runtime)) as web:
        assert web.get("/api/v1/invoices").status_code == 401
        assert web.post("/api/v1/orders/example/dispatch", json={}).status_code == 401
        assert (
            web.get(
                "/api/v1/invoices", headers={"Authorization": "Bearer ledger-secret"}
            ).status_code
            == 200
        )


def test_payment_reference_prevents_double_post(client: WebClient, runtime: Runtime) -> None:
    """A retried bank receipt with the same reference keeps a single payment."""
    shop = pick_shop(runtime)
    body = {"customer_id": shop.customer_id, **_receipt(runtime, 100)}
    assert client.post("/api/v1/payments", json={**body, "amount_paise": 1.25}).status_code == 422
    assert client.post("/api/v1/payments", json={**body, "mode": "unknown"}).status_code == 422
    assert client.post("/api/v1/payments", json=body).status_code == 201
    assert client.post("/api/v1/payments", json=body).status_code == 409
    assert len(client.get("/api/v1/payments").json()["items"]) == 1
