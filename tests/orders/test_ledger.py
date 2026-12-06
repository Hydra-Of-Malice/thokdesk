"""Store-level GST, FIFO allocation and rollback coverage."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from tests.orders.factories import Clock, make_order, stock_line
from tests.replies.builders import catalogue
from thokdesk.domain import Catalogue, Customer, Invoice, Order, OrderStatus, StockLevel, UnitKind
from thokdesk.domain.enums import PriceBasis, ReasonCode
from thokdesk.domain.pricing import LineQuote
from thokdesk.orders import Store, transition
from thokdesk.orders.ledger import Receipt
from thokdesk.orders.stock import ReservationConflict

TODAY = date(2026, 12, 7)


def _shop(state: str = "07") -> Customer:
    return Customer(
        customer_id="C001",
        shop_name="Shop",
        wa_id="919800000001",
        area="Test",
        price_list_id="std",
        credit_limit_paise=10_000,
        credit_days=14,
        gst_state_code=state,
    )


def _pending(store: Store, order_id: str = "O-1") -> Order:
    sku = _catalogue().skus[0]
    order = make_order(
        order_id,
        stock_line(1, sku.sku_id, 10, filled=2),
        status=OrderStatus.AWAITING_OWNER_APPROVAL,
    )
    order.lines[0].quote = LineQuote(
        sku_id=sku.sku_id,
        unit=UnitKind.PIECE,
        qty=2,
        unit_price_paise=512,
        line_total_paise=1024,
        basis=PriceBasis.LIST_PRICE,
    )
    order.subtotal_paise = 1024
    if not store.stock_snapshot():
        store.seed_stock([StockLevel(sku_id=sku.sku_id, on_hand_pieces=20)])
    store.save_order(order)
    return order


def _catalogue() -> Catalogue:
    sku = catalogue().skus[0].model_copy(update={"gst_bp": 500})
    return Catalogue(skus=(sku,))


@pytest.mark.parametrize(("state", "cgst", "sgst", "igst"), [("07", 24, 25, 0), ("09", 0, 0, 49)])
def test_gst_backs_out_of_the_filled_line(
    store: Store, state: str, cgst: int, sgst: int, igst: int
) -> None:
    """At 5% inclusive, a 1,024 paise partial fill has 49 paise tax and 975 taxable."""
    order = _pending(store)
    store.approve_order(order, _shop(state), _catalogue(), TODAY, channel="webchat")
    invoice = store.list_invoices()[0]
    (line,) = invoice.lines
    assert (line.taxable_paise, line.cgst_paise, line.sgst_paise, line.igst_paise) == (
        975,
        cgst,
        sgst,
        igst,
    )
    assert line.quantity == 2
    assert line.total_paise == invoice.amount_paise == 1024
    assert invoice.due_on == date(2026, 12, 21)


def _opening(invoice_id: str, day: int) -> Invoice:
    return Invoice(
        invoice_id=invoice_id,
        customer_id="C001",
        issued_on=date(2026, 12, day),
        due_on=date(2026, 12, day + 14),
        amount_paise=500,
        paid_paise=100,
    )


def _receipt(amount: int, reference: str) -> Receipt:
    return Receipt(amount_paise=amount, mode="neft", reference=reference, received_on=TODAY)


def test_payment_spans_oldest_invoices_including_seed(store: Store) -> None:
    """Allocate in issue-date order and carry any surplus to the next invoice."""
    seed = [_opening("A-newer", 2), _opening("Z-older", 1)]
    shop = _shop()
    store.initialize_ledger(seed, [shop], _catalogue(), TODAY)
    first = store.record_payment(shop.customer_id, _receipt(550, "one"))
    assert first.allocations == {"Z-older": 400, "A-newer": 150}
    assert store.get_invoice("Z-older").outstanding_paise == 0
    assert store.get_invoice("A-newer").outstanding_paise == 250

    excess = store.record_payment(shop.customer_id, _receipt(300, "two"))
    assert excess.allocations == {"A-newer": 250}
    order = _pending(store)
    store.approve_order(order, shop, _catalogue(), TODAY, channel="webchat")
    assert store.get_invoice("INV-O-1").outstanding_paise == 974
    assert next(
        p for p in store.list_payments() if p.payment_id == excess.payment_id
    ).allocations == {
        "A-newer": 250,
        "INV-O-1": 50,
    }


def test_concurrent_payments_only_apply_open_balance(file_store: Store) -> None:
    """Two simultaneous receipts can settle an invoice once and leave excess on account."""
    shop = _shop()
    file_store.initialize_ledger([_opening("OPEN", 1)], [shop], _catalogue(), TODAY)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(
            pool.map(
                lambda ref: file_store.record_payment(shop.customer_id, _receipt(300, ref)),
                ("first", "second"),
            )
        )
    assert sorted(p.allocations["OPEN"] for p in file_store.list_payments()) == [100, 300]
    assert file_store.get_invoice("OPEN").paid_paise == 500
    assert file_store.verify_audit_chain()


def test_cancel_approved_order_releases_stock_and_restores_credit(store: Store) -> None:
    """Cancellation before dispatch voids the invoice and credits the recorded payment."""
    shop = _shop()
    approved = store.approve_order(_pending(store), shop, _catalogue(), TODAY, channel="webchat")
    store.record_payment(shop.customer_id, _receipt(100, "one"))
    store.save_order(transition(approved, OrderStatus.CANCELLED))
    invoice = store.get_invoice(f"INV-{approved.order_id}")
    assert invoice.status == "void"
    assert invoice.outstanding_paise == 0
    assert store.list_payments()[0].allocations == {}
    assert next(iter(store.stock_snapshot().values())).reserved_pieces == 0
    assert {"invoice_voided", "order_cancelled"} <= {
        item["event"] for item in store.audit_log(approved.order_id)
    }


def test_dispatch_rolls_back_when_reservation_is_missing(store: Store) -> None:
    """Stock conflicts preserve the approved state and its saved version."""
    approved = store.approve_order(_pending(store), _shop(), _catalogue(), TODAY, channel="webchat")
    store.release_stock(approved)
    before = store.stock_snapshot()
    with pytest.raises(ReservationConflict):
        store.dispatch_order(approved.order_id)
    assert store.get_order(approved.order_id) == approved
    assert store.order_history(approved.order_id)[-1] == approved
    assert store.stock_snapshot() == before
    assert all(e["event"] != "order_dispatched" for e in store.audit_log())


def test_startup_backfills_existing_approval_once(store: Store) -> None:
    """Upgrade an order approved with the old store and preserve its invoice on restart."""
    shop = _shop()
    order = _pending(store)
    store.reserve_stock(order)
    approved = transition(order, OrderStatus.APPROVED, reason=ReasonCode.OWNER_APPROVED)
    store.save_order(approved)

    for _ in range(2):
        store.initialize_ledger([], [shop], _catalogue(), TODAY)

    (invoice,) = store.list_invoices(customer_id=shop.customer_id)
    assert invoice.order_id == approved.order_id
    assert invoice.outstanding_paise == 1024
    dispatched = store.dispatch_order(order.order_id)
    assert dispatched.status is OrderStatus.DISPATCHED
    assert next(iter(store.stock_snapshot().values())).on_hand_pieces == 18


def test_same_day_invoices_are_paid_in_issuance_order(store: Store, clock: Clock) -> None:
    """An earlier invoice on the same business date takes payment first."""
    shop = _shop()
    for order_id in ("Z-first", "A-second"):
        store.approve_order(_pending(store, order_id), shop, _catalogue(), TODAY, channel="webchat")
        clock.advance(seconds=1)
    payment = store.record_payment(shop.customer_id, _receipt(100, "one"))
    assert payment.allocations == {"INV-Z-first": 100}
