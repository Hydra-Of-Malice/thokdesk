"""Repeat order ("pichhla order dobara bhej do") and order status ("mera order kahan hai")."""

from __future__ import annotations

import pytest

from tests.app.support import button_for, inbound
from thokdesk.app.order_status import is_status_question
from thokdesk.app.runtime import Runtime
from thokdesk.domain.enums import Language, OrderStatus
from thokdesk.domain.messages import GateResult

SHOP = "919999900024"
OVERDUE_SHOP = "919999900007"
ORDER = "lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti"


def say(rt: Runtime, text: str, sender: str = SHOP) -> list[GateResult]:
    return rt.pipeline.handle(inbound(sender, text))


def tap(rt: Runtime, results: list[GateResult], to: str) -> list[GateResult]:
    button = button_for(results, to)
    assert button is not None
    return rt.pipeline.handle(inbound(to, button=button))


def book(rt: Runtime) -> str:
    readback = say(rt, ORDER)
    confirmed = tap(rt, readback, SHOP)
    tap(rt, confirmed, rt.owner_id)
    order_id = next(r.message.order_id for r in readback if r.message.order_id)
    stored = rt.store.get_order(order_id)
    assert stored is not None and stored.status is OrderStatus.APPROVED
    return order_id


def reply(results: list[GateResult]) -> GateResult:
    [only] = [r for r in results if r.released]
    return only


# ---------------------------------------------------------------------- repeat order


def test_repeat_without_a_booked_order_asks_for_the_items(runtime: Runtime) -> None:
    out = reply(say(runtime, "pichhla order dobara bhej do"))
    assert "pichhla approved order nahi mila" in out.message.text
    assert runtime.store.list_orders() == []


@pytest.mark.parametrize(
    "text", ["pichhla order dobara bhej do", "same as last time", "पिछला ऑर्डर भेज दो"]
)
def test_repeat_reads_back_the_last_booked_lines_priced_today(runtime: Runtime, text: str) -> None:
    first = book(runtime)
    results = say(runtime, text)
    readback = next(r for r in results if r.released and r.message.kind == "readback")
    new = runtime.store.get_order(readback.message.order_id or "")
    old = runtime.store.get_order(first)
    assert new is not None and old is not None and new.order_id != first
    assert new.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION  # the shop confirms again
    assert [(line.sku_id, line.qty_in_unit) for line in new.lines] == [
        (line.sku_id, line.qty_in_unit) for line in old.lines
    ]
    assert all(line.quote is not None for line in new.lines)  # priced by the engine today
    events = [e["event"] for e in runtime.store.audit_log(new.order_id)]
    assert "repeat_order" in events and "decision" in events


def test_repeat_is_checked_for_credit_again(runtime: Runtime) -> None:
    book(runtime)
    shop = runtime.world.customer_by_wa_id(SHOP)
    assert shop is not None
    runtime.master.update_customer(shop.customer_id, {"credit_limit_paise": 100}, actor="test")
    results = say(runtime, "pichhla order dobara bhej do")
    new_id = next(r.message.order_id for r in results if r.message.order_id)
    assert runtime.store.get_order(new_id).status is OrderStatus.HELD  # type: ignore[union-attr]


# ---------------------------------------------------------------------- order status


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("mera order kahan hai", True),
        ("order status", True),
        ("मेरा ऑर्डर कहाँ है", True),
        ("where is my order?", True),
        ("mera order kab aayega", True),
        ("mera order: 2 peti parle g", False),
        ("order bhej do 2 peti maggi", False),
    ],
)
def test_status_questions_are_recognised(text: str, expected: bool) -> None:
    assert is_status_question(text) is expected


def test_status_with_no_open_order(runtime: Runtime) -> None:
    out = reply(say(runtime, "mera order kahan hai"))
    assert "koi khula order nahi" in out.message.text
    assert runtime.store.list_orders() == []  # the question never became an order


def test_status_follows_the_order_through_each_step(runtime: Runtime) -> None:
    readback = say(runtime, ORDER)
    order_id = next(r.message.order_id for r in readback if r.message.order_id)
    assert "check" in reply(say(runtime, "order status")).message.text
    confirmed = tap(runtime, readback, SHOP)
    assert "मंज़ूरी" in reply(say(runtime, "मेरा ऑर्डर कहाँ है")).message.text
    tap(runtime, confirmed, runtime.owner_id)
    approved = reply(say(runtime, "where is my order"))
    assert approved.released and f"#{order_id} is approved" in approved.message.text
    runtime.pipeline.dispatch(order_id)
    assert "dispatch ho gaya" in reply(say(runtime, "mera order kahan hai")).message.text
    runtime.pipeline.deliver(order_id)
    assert "delivered" in reply(say(runtime, "status")).message.text


def test_status_of_a_held_order_gives_the_reason_without_amounts(runtime: Runtime) -> None:
    say(runtime, "3 cases top ramen", OVERDUE_SHOP)
    out = reply(say(runtime, "mera order kab aayega", OVERDUE_SHOP))
    assert out.message.language is Language.HINGLISH
    assert "purana bill baaki" in out.message.text and "₹" not in out.message.text
