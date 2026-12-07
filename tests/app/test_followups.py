"""Payment follow-ups through the owner API, the outbound gate and the web chat transcript."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from tests.app.support import OWNER, WebClient, make_settings
from tests.database import database_url
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.domain import Customer, Invoice, Language, SenderTier
from thokdesk.domain.world import World
from thokdesk.pricing import format_inr

PATH = "/api/v1/followups/payment-reminders"
START = datetime(2026, 12, 7, 5, 0, tzinfo=UTC)  # 10:30 IST


@dataclass
class Desk:
    """A running app whose seed ledger has a few freshly overdue shops added."""

    client: WebClient
    runtime: Runtime
    shops: dict[str, Customer]  # "gentle_hl", "gentle_hi", "gentle_en", "firm"
    advance: Callable[[timedelta], None]


def _fresh_shop(world: World, language: Language, taken: set[str]) -> Customer:
    """A known shop in ``language`` with nothing overdue in the seed ledger."""
    late = {inv.customer_id for inv in world.invoices if inv.days_overdue(world.today) > 0}
    shop = next(
        c
        for c in world.customers
        if c.preferred_language is language
        and c.sender_tier is SenderTier.KNOWN
        and c.customer_id not in late | taken
    )
    taken.add(shop.customer_id)
    return shop


def _invoice(shop: Customer, today: date, days_late: int, amount: int) -> Invoice:
    return Invoice(
        invoice_id=f"INV-TEST-{shop.customer_id}",
        customer_id=shop.customer_id,
        issued_on=today - timedelta(days=days_late + shop.credit_days),
        due_on=today - timedelta(days=days_late),
        amount_paise=amount,
    )


def _desk(tmp_path: Path, world: World, **overrides: Any) -> Iterator[Desk]:
    taken: set[str] = set()
    shops = {
        "gentle_hl": _fresh_shop(world, Language.HINGLISH, taken),
        "gentle_hi": _fresh_shop(world, Language.HINDI, taken),
        "gentle_en": _fresh_shop(world, Language.ENGLISH, taken),
        "firm": _fresh_shop(world, Language.HINGLISH, taken),
    }
    extra = [
        _invoice(shops["gentle_hl"], world.today, 4, 1_234_550),
        _invoice(shops["gentle_hi"], world.today, 2, 845_000),
        _invoice(shops["gentle_en"], world.today, 6, 512_300),
        _invoice(shops["firm"], world.today, 15, 2_310_000),
    ]
    world = world.model_copy(update={"invoices": [*world.invoices, *extra]})
    now = [START]

    def advance(delta: timedelta) -> None:
        now[0] += delta

    url = database_url(f"sqlite:///{(tmp_path / 'followups.db').as_posix()}")
    settings = make_settings(url, **overrides)
    runtime = build_runtime(settings, world=world, whatsapp=None, clock=lambda: now[0])
    try:
        with WebClient(create_app(settings, runtime=runtime)) as client:
            yield Desk(client, runtime, shops, advance)
    finally:
        runtime.store.close()


@pytest.fixture
def desk(tmp_path: Path, world: World) -> Iterator[Desk]:
    yield from _desk(tmp_path, world)


def _items(desk: Desk) -> dict[str, dict[str, Any]]:
    response = desk.client.get(PATH)
    assert response.status_code == 200, response.text
    return {item["customer_id"]: item for item in response.json()["items"]}


def _send(desk: Desk, **body: Any) -> dict[str, Any]:
    response = desk.client.post(f"{PATH}/send", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _outgoing(desk: Desk, sender: str) -> list[str]:
    entries = desk.client.get(f"/chat/{sender}/messages").json()["entries"]
    return [e["text"] for e in entries if e["direction"] == "out"]


def _events(desk: Desk, event: str) -> list[dict[str, Any]]:
    return [e["payload"] for e in desk.runtime.store.audit_log() if e["event"] == event]


def test_preview_lists_tiers_text_and_reasons(desk: Desk) -> None:
    """Every overdue shop appears with its tier, ledger figures, the exact text and why."""
    items = _items(desk)
    runtime = desk.runtime
    for key, tier in (("gentle_hl", "gentle"), ("gentle_hi", "gentle"), ("firm", "firm")):
        shop = desk.shops[key]
        item = items[shop.customer_id]
        ledger = runtime.pipeline.ledger(shop)
        assert item["tier"] == tier
        assert item["eligible"] is True and item["action"] == "message"
        assert item["overdue"]["paise"] == ledger.overdue_paise
        assert item["days_overdue"] == ledger.oldest_overdue_days
        assert format_inr(ledger.overdue_paise) in item["text"]
        assert item["why"]
    assert "भुगतान" in items[desk.shops["gentle_hi"].customer_id]["text"]
    assert "khaate" in items[desk.shops["gentle_hl"].customer_id]["text"]
    assert "balance" in items[desk.shops["gentle_en"].customer_id]["text"]

    calls = [i for i in items.values() if i["tier"] == "owner_call"]
    assert calls and all(i["action"] == "call" and i["text"] is None for i in calls)
    assert all(i["days_overdue"] > 30 and i["call_note"] for i in calls)
    blocked = [i for i in items.values() if "blocked_shop" in i["skip_reasons"]]
    assert blocked and all(not i["eligible"] for i in blocked)
    assert not _events(desk, "payment_reminder_sent")


def test_overdue_shop_gets_a_reminder_in_its_language(desk: Desk) -> None:
    """The reminder passes the gate, lands in each shop's web chat and is audited."""
    shops = [desk.shops[k] for k in ("gentle_hl", "gentle_hi", "gentle_en", "firm")]
    result = _send(desk, customer_ids=[s.customer_id for s in shops])
    assert result["sent"] == 4 and result["blocked"] == 0
    for shop in shops:
        texts = _outgoing(desk, shop.wa_id)
        assert len(texts) == 1
        overdue = desk.runtime.pipeline.ledger(shop).overdue_paise
        assert format_inr(overdue) in texts[0]
    assert "भुगतान" in _outgoing(desk, desk.shops["gentle_hi"].wa_id)[0]
    assert "Kripya jaldi" in _outgoing(desk, desk.shops["firm"].wa_id)[0]
    assert "Please make the payment" in _outgoing(desk, desk.shops["gentle_en"].wa_id)[0]

    sent = _events(desk, "payment_reminder_sent")
    assert {p["customer_id"] for p in sent} == {s.customer_id for s in shops}
    outbound = [p for p in _events(desk, "outbound") if p["kind"] == "payment_reminder"]
    assert len(outbound) == 4 and all(p["released"] for p in outbound)
    history = desk.client.get(f"{PATH}/history").json()["items"]
    assert [h["event"] for h in history] == ["payment_reminder_sent"] * 4
    assert history[0]["customer_id"] == shops[-1].customer_id  # newest first
    assert desk.runtime.store.verify_audit_chain()


def test_cooldown_allows_one_reminder_per_shop_per_window(desk: Desk) -> None:
    shop = desk.shops["gentle_hl"]
    assert _send(desk, customer_ids=[shop.customer_id])["sent"] == 1
    again = _send(desk, customer_ids=[shop.customer_id])
    assert again["sent"] == 0 and again["results"][0]["reasons"] == ["cooldown"]
    assert "cooldown" in _items(desk)[shop.customer_id]["skip_reasons"]
    everyone = _send(desk, all=True)
    assert shop.customer_id not in {r["customer_id"] for r in everyone["results"]}
    assert len(_outgoing(desk, shop.wa_id)) == 1

    desk.advance(timedelta(days=2, hours=23))
    assert _send(desk, customer_ids=[shop.customer_id])["sent"] == 0
    desk.advance(timedelta(hours=2))
    assert _send(desk, customer_ids=[shop.customer_id])["sent"] == 1
    assert len(_outgoing(desk, shop.wa_id)) == 2
    blocked = _events(desk, "payment_reminder_blocked")
    assert [p["reasons"] for p in blocked] == [["cooldown"], ["cooldown"]]


def test_kill_switch_blocks_every_shop_reminder(desk: Desk) -> None:
    assert desk.client.post("/api/v1/kill-switch", json={"on": True}).status_code == 200
    items = _items(desk)
    shop = desk.shops["gentle_hl"]
    assert "kill_switch_on" in items[shop.customer_id]["skip_reasons"]

    result = _send(desk, all=True)
    assert result["sent"] == 0
    blocked = {r["customer_id"]: r for r in result["results"] if r["status"] == "blocked"}
    for key in ("gentle_hl", "gentle_hi", "gentle_en", "firm"):
        assert blocked[desk.shops[key].customer_id]["reasons"] == ["kill_switch_on"]
        assert _outgoing(desk, desk.shops[key].wa_id) == []
    assert not _events(desk, "payment_reminder_sent")
    assert len(_events(desk, "payment_reminder_blocked")) == 4
    # The owner's call list is not a customer message: those tasks still reach the owner.
    assert result["call_task"] > 0


def test_long_overdue_shop_becomes_an_owner_call_task(desk: Desk) -> None:
    items = _items(desk)
    call = next(i for i in items.values() if i["tier"] == "owner_call" and i["eligible"])
    shop = desk.runtime.world.customer(call["customer_id"])

    result = _send(desk, customer_ids=[shop.customer_id])
    assert result["call_task"] == 1 and result["sent"] == 0
    assert _outgoing(desk, shop.wa_id) == []  # nothing goes to the shop
    owner = _outgoing(desk, OWNER)
    assert any(t.startswith(f"Call {shop.shop_name}") for t in owner)
    assert call["overdue"]["display"] in owner[-1]
    tasks = desk.client.get(PATH).json()["call_tasks"]
    assert [t["customer_id"] for t in tasks] == [shop.customer_id]
    assert _items(desk)[shop.customer_id]["skip_reasons"] == ["cooldown"]
    assert _events(desk, "payment_reminder_owner_call")[0]["days_overdue"] > 30


def test_payment_reply_after_a_reminder_creates_a_claim(desk: Desk) -> None:
    """The shop's answer runs through the normal pipeline: a claim, not an order."""
    shop = desk.shops["gentle_hl"]
    _send(desk, customer_ids=[shop.customer_id])
    response = desk.client.post(f"/chat/{shop.wa_id}", data={"text": "payment kar diya UTR 8812"})
    assert response.status_code == 200 and desk.runtime.worker.wait_idle(10)
    claims = desk.client.get("/api/v1/payment-claims").json()["items"]
    assert [(c["customer_id"], c["status"]) for c in claims] == [(shop.customer_id, "pending")]
    assert "verify" in _outgoing(desk, shop.wa_id)[-1]
    assert desk.runtime.store.list_orders(customer_id=shop.customer_id) == []

    desk.advance(timedelta(days=5))  # past the cooldown: the claim alone holds the reminder
    item = _items(desk)[shop.customer_id]
    assert item["skip_reasons"] == ["payment_claim_pending"]
    assert _send(desk, all=True)["results"]
    assert len([t for t in _outgoing(desk, shop.wa_id) if "khaate" in t]) == 1


def test_promise_to_pay_later_takes_the_normal_path(desk: Desk) -> None:
    shop = desk.shops["gentle_hl"]
    _send(desk, customer_ids=[shop.customer_id])
    response = desk.client.post(f"/chat/{shop.wa_id}", data={"text": "kal de dunga"})
    assert response.status_code == 200 and desk.runtime.worker.wait_idle(10)
    assert desk.client.get("/api/v1/payment-claims").json()["items"] == []
    assert desk.runtime.store.list_orders(customer_id=shop.customer_id) == []
    assert len(_outgoing(desk, shop.wa_id)) == 2  # the reminder, then the usual reply


def test_blocked_and_unknown_requests_are_audited(desk: Desk) -> None:
    blocked = next(c for c in desk.runtime.world.customers if c.sender_tier is SenderTier.BLOCKED)
    clean = next(
        c
        for c in desk.runtime.world.customers
        if c.sender_tier is SenderTier.KNOWN
        and desk.runtime.pipeline.ledger(c).overdue_paise == 0
        and c.customer_id not in {s.customer_id for s in desk.shops.values()}
    )
    result = _send(desk, customer_ids=[blocked.customer_id, clean.customer_id])
    reasons = {r["customer_id"]: r["reasons"] for r in result["results"]}
    assert "blocked_shop" in reasons[blocked.customer_id]
    assert reasons[clean.customer_id] == ["nothing_overdue"]
    assert _outgoing(desk, blocked.wa_id) == [] and _outgoing(desk, clean.wa_id) == []
    assert len(_events(desk, "payment_reminder_blocked")) == 2
    assert desk.client.post(f"{PATH}/send", json={}).status_code == 422
    assert desk.client.post(f"{PATH}/send", json={"all": True, "customer_ids": []}).status_code == (
        422
    )


def test_commitment_checker_holds_an_untraceable_number(tmp_path: Path, world: World) -> None:
    """A UPI id that is only digits is a figure nobody approved: the gate holds the reminder."""
    for desk in _desk(tmp_path, world, payment_reminder_upi_id="9988776655"):
        shop = desk.shops["gentle_hl"]
        result = _send(desk, customer_ids=[shop.customer_id])
        assert result["blocked"] == 1
        assert "commitment_blocked" in result["results"][0]["reasons"]
        assert _outgoing(desk, shop.wa_id) == []  # no fallback notice for a reminder
        held = desk.client.get("/api/v1/outbound/blocked").json()["items"]
        assert held


def test_upi_line_is_included_when_configured(tmp_path: Path, world: World) -> None:
    for desk in _desk(tmp_path, world, payment_reminder_upi_id="thokdesk@okaxis"):
        shop = desk.shops["gentle_hi"]
        assert _send(desk, customer_ids=[shop.customer_id])["sent"] == 1
        assert "UPI से भेजने के लिए: thokdesk@okaxis" in _outgoing(desk, shop.wa_id)[0]


def test_daily_schedule_is_off_by_default(desk: Desk) -> None:
    desk.runtime.sweep(force=True)
    assert not _events(desk, "payment_reminder_run")
    assert _outgoing(desk, desk.shops["gentle_hl"].wa_id) == []


def test_daily_schedule_runs_once_per_day(tmp_path: Path, world: World) -> None:
    for desk in _desk(tmp_path, world, payment_reminders_auto=True):
        desk.runtime.sweep(force=True)
        desk.runtime.sweep(force=True)
        runs = _events(desk, "payment_reminder_run")
        assert len(runs) == 1 and runs[0]["day"] == "2026-12-07"
        assert runs[0]["sent"] == 4 and runs[0]["call_task"] > 0
        assert len(_outgoing(desk, desk.shops["firm"].wa_id)) == 1
        assert {p["actor"] for p in _events(desk, "payment_reminder_sent")} == {"schedule"}

        desk.advance(timedelta(days=1))  # next day, still inside the cooldown
        desk.runtime.sweep(force=True)
        runs = _events(desk, "payment_reminder_run")
        assert len(runs) == 2 and runs[1]["sent"] == 0
        assert len(_outgoing(desk, desk.shops["firm"].wa_id)) == 1
