"""The credit recheck inside ``Store.approve_order``: hold instead of invoice, override, races."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import Any

import pytest

from tests.orders.test_ledger import TODAY, _catalogue, _pending, _shop
from thokdesk.domain import Customer, Invoice, Order, OrderStatus, ReasonCode
from thokdesk.orders import CREDIT_OVERRIDE_USED, CREDIT_RECHECK_FAILED, StaleOrderVersion, Store
from thokdesk.rules import RulesPolicy

R = ReasonCode
ORDER_VALUE = 1024  # each ``_pending`` order


def _limited(limit: int) -> Customer:
    return _shop().model_copy(update={"credit_limit_paise": limit})


def _events(store: Store, order_id: str, event: str) -> list[dict[str, Any]]:
    return [e["payload"] for e in store.audit_log(order_id) if e["event"] == event]


def _approve(store: Store, order: Order, shop: Customer, **kw: Any) -> Order:
    return store.approve_order(order, shop, _catalogue(), TODAY, channel="dashboard", **kw)


def _reserved(store: Store) -> int:
    return sum(level.reserved_pieces for level in store.stock_snapshot().values())


def test_second_order_on_the_same_headroom_is_held_not_invoiced(store: Store) -> None:
    shop = _limited(1500)  # one 1,024 order fits, two do not
    first, second = _pending(store, "O-1"), _pending(store, "O-2")
    store.reserve_stock(first)
    store.reserve_stock(second)
    assert _reserved(store) == 4

    approved = _approve(store, first, shop)
    assert approved.status is OrderStatus.APPROVED
    held = _approve(store, second, shop)

    assert held.status is OrderStatus.HELD
    assert held.version == second.version + 1
    assert R.CREDIT_LIMIT_EXCEEDED in held.reason_codes
    assert R.OWNER_APPROVED not in held.reason_codes
    assert store.get_order("O-2") == held
    assert store.order_history("O-2")[-1] == held
    assert [i.order_id for i in store.list_invoices()] == ["O-1"]
    assert _reserved(store) == 2  # the held order's stock went back
    (payload,) = _events(store, "O-2", CREDIT_RECHECK_FAILED)
    assert payload["reasons"] == ["credit_limit_exceeded"]
    assert payload["outstanding_before_paise"] == ORDER_VALUE
    assert payload["outstanding_after_paise"] == 2 * ORDER_VALUE
    assert payload["credit_limit_paise"] == 1500
    assert payload["headroom_paise"] == 1500 - ORDER_VALUE
    assert payload["order_value_paise"] == ORDER_VALUE
    assert payload["from_status"] == "awaiting_owner_approval"
    assert payload["status"] == "held"
    assert payload["via"] == "dashboard"
    assert payload["released"] == {_catalogue().skus[0].sku_id: 2}
    assert payload["explanation"][0].startswith("Credit limit exceeded")
    assert not _events(store, "O-2", "owner_approved")
    assert not _events(store, "O-2", "invoice_issued")
    assert store.verify_audit_chain()


def test_a_shop_that_became_overdue_is_held(store: Store) -> None:
    shop = _shop()
    overdue = Invoice(
        invoice_id="OPEN-1",
        customer_id=shop.customer_id,
        issued_on=TODAY - timedelta(days=40),
        due_on=TODAY - timedelta(days=10),
        amount_paise=500,
    )
    store.initialize_ledger([overdue], [shop], _catalogue(), TODAY)
    held = _approve(store, _pending(store), shop)
    assert held.status is OrderStatus.HELD
    assert R.OVERDUE_INVOICE in held.reason_codes
    (payload,) = _events(store, held.order_id, CREDIT_RECHECK_FAILED)
    assert payload["reasons"] == ["overdue_invoice"]
    assert payload["oldest_overdue_days"] == 10
    assert payload["overdue_paise"] == 500
    assert payload["overdue_grace_days"] == 7
    assert store.list_invoices(customer_id=shop.customer_id)[0].invoice_id == "OPEN-1"
    assert len(store.list_invoices()) == 1


def test_the_overdue_grace_comes_from_the_policy(store: Store) -> None:
    shop = _shop()
    late = Invoice(
        invoice_id="OPEN-1",
        customer_id=shop.customer_id,
        issued_on=TODAY - timedelta(days=20),
        due_on=TODAY - timedelta(days=3),
        amount_paise=500,
    )
    store.initialize_ledger([late], [shop], _catalogue(), TODAY)
    order = _pending(store)
    lenient = _approve(store, order, shop, policy=RulesPolicy(overdue_grace_days=3))
    assert lenient.status is OrderStatus.APPROVED


def test_a_recorded_owner_override_lets_the_approval_through(store: Store) -> None:
    shop = _limited(1000)  # even one order is over the limit
    approved = _approve(store, _pending(store), shop, owner_credit_override=True)
    assert approved.status is OrderStatus.APPROVED
    assert len(store.list_invoices()) == 1
    (payload,) = _events(store, approved.order_id, CREDIT_OVERRIDE_USED)
    assert payload["reason"] == "owner_credit_override"
    assert payload["reasons"] == ["credit_limit_exceeded"]
    assert payload["outstanding_after_paise"] == ORDER_VALUE
    events = [e["event"] for e in store.audit_log(approved.order_id)]
    assert events.index(CREDIT_OVERRIDE_USED) < events.index("owner_approved")
    assert not _events(store, approved.order_id, CREDIT_RECHECK_FAILED)


def test_a_passing_check_records_nothing_extra(store: Store) -> None:
    approved = _approve(store, _pending(store), _shop(), owner_credit_override=True)
    assert approved.status is OrderStatus.APPROVED
    events = {e["event"] for e in store.audit_log(approved.order_id)}
    assert not {CREDIT_OVERRIDE_USED, CREDIT_RECHECK_FAILED} & events


def test_a_stale_approval_is_still_refused(store: Store) -> None:
    shop = _limited(1500)
    order = _pending(store)
    _approve(store, order, shop)
    with pytest.raises(StaleOrderVersion):
        _approve(store, order, shop)


def test_concurrent_approvals_cannot_spend_the_same_headroom(file_store: Store) -> None:
    """Two approvals racing on one shop's headroom: one invoice, one credit hold."""
    shop = _limited(1500)
    orders = [_pending(file_store, "O-1"), _pending(file_store, "O-2")]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda o: _approve(file_store, o, shop), orders))
    assert sorted(o.status.value for o in results) == ["approved", "held"]
    assert len(file_store.list_invoices()) == 1
    held = next(o for o in results if o.status is OrderStatus.HELD)
    assert _events(file_store, held.order_id, CREDIT_RECHECK_FAILED)
    assert file_store.verify_audit_chain()
