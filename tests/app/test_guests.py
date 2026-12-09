"""Guest WhatsApp demo: a stranger who texts the join word becomes a temporary synthetic shop,
orders through the normal pipeline and approves their own orders, without touching the real
owner, the shared-number silence for everyone else, or the audit log's privacy."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.app.support import WebClient, button_for, inbound
from thokdesk.app.guests import GUEST_AREA, GuestDesk, GuestsFull
from thokdesk.app.main import create_app
from thokdesk.app.master_data import MasterDataError
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.app.views import order_actions
from thokdesk.config import Settings
from thokdesk.domain.enums import InputKind, OrderStatus, ReasonCode, SenderTier
from thokdesk.domain.messages import GateResult, InboundMessage
from thokdesk.domain.world import World

GUEST = "919812345678"
REAL_OWNER = "919000000999"
ORDER = "lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti"


class StubWhatsApp:
    """Stands in for a configured WhatsApp client; sends nothing."""

    def close(self) -> None:
        pass


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def make_runtime(settings: Settings, world: World) -> Iterator[Callable[..., Runtime]]:
    built: list[Runtime] = []

    def make(**overrides: Any) -> Runtime:
        values = {"guest_demo": True, "thokdesk_shared_number": True, **overrides}
        rt = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
        built.append(rt)
        return rt

    yield make
    for rt in built:
        rt.store.close()


@pytest.fixture
def guest_rt(make_runtime: Callable[..., Runtime]) -> Runtime:
    """Guest demo on, shared number on, a real owner number and a public URL configured."""
    return make_runtime(owner_wa_id=REAL_OWNER, public_base_url="https://desk.example")


@pytest.fixture
def desk(guest_rt: Runtime) -> GuestDesk:
    return guest_rt.guests


def send(rt: Runtime, text: str, sender: str = GUEST) -> list[GateResult]:
    return rt.pipeline.handle(inbound(sender, text, channel="whatsapp"))


def tap(rt: Runtime, results: list[GateResult], to: str, index: int = 0) -> list[GateResult]:
    button = button_for(results, to, index)
    assert button is not None, f"no button {index} for {to}"
    return rt.pipeline.handle(inbound(to, button=button, channel="whatsapp"))


def released(results: list[GateResult], kind: str | None = None) -> list[GateResult]:
    return [r for r in results if r.released and (kind is None or r.message.kind == kind)]


def seller_decides(rt: Runtime, order_id: str, decision: str = "approve") -> list[GateResult]:
    """What the seller console's Approve or Reject does: the owner taps the order's action."""
    order = rt.store.get_order(order_id)
    assert order is not None
    action = next(a for a in order_actions(order, rt.pipeline.secret) if a["route"] == decision)
    return rt.pipeline.handle(
        InboundMessage(
            message_id=f"console-{order_id}-{decision}",
            channel="dashboard",
            sender_id=rt.owner_id,
            received_at=datetime.now(tz=UTC),
            kind=InputKind.BUTTON,
            text=decision.title(),
            button_payload=action["token"],
        )
    )


def join(rt: Runtime, word: str = "THOK demo", sender: str = GUEST) -> list[GateResult]:
    """The join word (or "hi") shows the buyer / seller menu; "1" picks Buyer, which registers
    the guest shop and sends the welcome and the shop list. Returns the "1" results."""
    send(rt, word, sender)
    return send(rt, "1", sender)


def place_and_confirm(rt: Runtime, text: str = ORDER) -> tuple[str, list[GateResult]]:
    """Join, order and confirm the read-back. Returns the order id and the confirm results."""
    join(rt)
    readback = send(rt, text)
    assert released(readback, "readback"), [r.message.kind for r in readback]
    confirmed = tap(rt, readback, GUEST)
    order_id = released(readback, "readback")[0].message.order_id
    assert order_id is not None
    return order_id, confirmed


# ---------------------------------------------------------------------- settings and GuestDesk


def test_guest_settings_default_off() -> None:
    defaults = Settings(_env_file=None)  # type: ignore[call-arg]
    assert defaults.guest_demo is False
    assert defaults.guest_join_word == "thok"
    assert defaults.guest_credit_limit_paise == 1_500_000
    assert defaults.whatsapp_display_number == ""


def test_join_word_is_whole_word_and_case_insensitive(desk: GuestDesk) -> None:
    assert desk.is_join("THOK demo")
    assert desk.is_join("hi, thok")
    assert not desk.is_join("thokdesk kya hai")
    assert not desk.is_join(None)


def test_a_greeting_joins_only_as_the_whole_message(make_runtime: Callable[..., Runtime]) -> None:
    desk = make_runtime(guest_greetings="hi, Hello,namaste").guests
    assert desk.is_join("hi") and desk.is_join("Hello!") and desk.is_join("  namaste ")
    assert not desk.is_join("hi need help with the qualifier exam")
    assert not desk.is_join("hey")


def test_greetings_are_off_by_default(desk: GuestDesk) -> None:
    assert not desk.is_join("hi")


def test_hi_gets_the_whole_walkthrough(make_runtime: Callable[..., Runtime]) -> None:
    rt = make_runtime(guest_greetings="hi", public_base_url="https://desk.example")
    results = join(rt, "hi")
    assert results and results[0].released
    text = results[0].message.text
    assert "How it works" in text and "https://desk.example/console/queue" in text
    assert "no sign-in" in text and "asks instead of guessing" in text
    assert rt.guests.is_guest(rt.world.customer_by_wa_id(GUEST))


def test_join_is_off_unless_enabled(make_runtime: Callable[..., Runtime]) -> None:
    assert not make_runtime(guest_demo=False).guests.is_join("thok demo")


def test_join_registers_a_known_shop_with_the_guest_limit(desk: GuestDesk) -> None:
    guest = desk.join(GUEST)
    assert guest.sender_tier is SenderTier.KNOWN
    assert guest.area == GUEST_AREA
    assert guest.credit_limit_paise == 1_500_000
    assert guest.shop_name.startswith("Guest shop ")
    assert "5678" not in guest.shop_name


def test_join_twice_returns_the_same_shop(desk: GuestDesk) -> None:
    assert desk.join(GUEST).customer_id == desk.join(GUEST).customer_id
    assert desk.active_count() == 1


def test_leave_removes_only_guests(desk: GuestDesk, guest_rt: Runtime) -> None:
    joined = desk.join(GUEST)
    assert desk.leave(GUEST) is True
    assert guest_rt.world.customer_by_wa_id(GUEST) is None
    kept = guest_rt.world.customer(joined.customer_id)  # orders still name a shop
    assert kept.sender_tier is SenderTier.BLOCKED and GUEST not in kept.wa_id
    seeded = guest_rt.world.customers[0]
    assert desk.leave(seeded.wa_id) is False
    assert guest_rt.world.customer_by_wa_id(seeded.wa_id) is not None
    with pytest.raises(MasterDataError):
        guest_rt.master.retire_guest(seeded.customer_id, actor="test")


def test_a_left_number_can_join_again(desk: GuestDesk) -> None:
    first = desk.join(GUEST)
    desk.leave(GUEST)
    assert desk.join(GUEST).customer_id != first.customer_id


def test_purge_removes_guests_past_the_time_limit(guest_rt: Runtime) -> None:
    clock = Clock()
    desk = GuestDesk(guest_rt.master, guest_rt.store, guest_rt.settings, now=clock)
    desk.join(GUEST)
    clock.advance(hours=47)
    assert desk.purge_expired() == 0
    clock.advance(hours=2)
    assert desk.purge_expired() == 1
    assert guest_rt.world.customer_by_wa_id(GUEST) is None
    assert desk.active_count() == 0


def test_rate_limit(desk: GuestDesk) -> None:
    desk.join(GUEST)
    assert all(desk.allow(GUEST) for _ in range(40))
    assert desk.allow(GUEST) is False


def test_full(make_runtime: Callable[..., Runtime]) -> None:
    desk = make_runtime(guest_max_active=1).guests
    desk.join(GUEST)
    with pytest.raises(GuestsFull):
        desk.join("919812345679")


def test_join_survives_a_restart(settings: Settings, world: World) -> None:
    values = {"guest_demo": True, "thokdesk_shared_number": True}
    first = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
    guest = first.guests.join(GUEST)
    first.store.close()
    second = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
    try:
        assert second.world.customer_by_wa_id(GUEST) == guest
        assert second.guests.active_count() == 1
    finally:
        second.store.close()


# ---------------------------------------------------------------------- pipeline


def test_unknown_sender_with_join_word_gets_welcome(guest_rt: Runtime) -> None:
    assert "Who are you" in send(guest_rt, "THOK demo")[0].message.text
    results = send(guest_rt, "1")
    assert results[0].released
    text = results[0].message.text
    assert "kirana shop" in text and "₹15,000" in text and "48 hours" in text
    assert results[0].message.to == GUEST
    assert guest_rt.guests.is_guest(guest_rt.world.customer_by_wa_id(GUEST))


def test_runtime_marks_the_join_message_as_handled(guest_rt: Runtime) -> None:
    assert guest_rt.pipeline.handles_sender(GUEST, "THOK demo")
    assert not guest_rt.pipeline.handles_sender(GUEST, "course ki fees?")


def test_shared_number_still_ignores_unknown_sender_without_join_word(guest_rt: Runtime) -> None:
    assert send(guest_rt, "course ki fees?") == []
    assert guest_rt.world.customer_by_wa_id(GUEST) is None


def test_join_word_on_the_web_chat_does_not_register(guest_rt: Runtime) -> None:
    results = guest_rt.pipeline.handle(inbound(GUEST, "THOK demo"))
    assert [r.message.reason_codes for r in released(results)] == [[ReasonCode.UNKNOWN_SENDER]]
    assert guest_rt.world.customer_by_wa_id(GUEST) is None


def test_join_word_is_ignored_when_the_demo_is_off(make_runtime: Callable[..., Runtime]) -> None:
    rt = make_runtime(guest_demo=False)
    assert send(rt, "THOK demo") == []
    assert rt.world.customer_by_wa_id(GUEST) is None


def test_guest_order_gets_a_readback(guest_rt: Runtime) -> None:
    join(guest_rt)
    results = send(guest_rt, ORDER)
    assert released(results, "readback")


def record_deliveries(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """(recipient, channel) of every message the pipeline hands to the outbox."""
    sent: list[tuple[str, str]] = []
    deliver = rt.pipeline._deliver

    def spy(message: Any, channel: str, order_id: str | None, *, owner: bool) -> None:
        sent.append((message.to, channel))
        deliver(message, channel, order_id, owner=owner)

    monkeypatch.setattr(rt.pipeline, "_deliver", spy)
    rt.pipeline.outbox.whatsapp = object()  # type: ignore[union-attr,assignment]
    monkeypatch.setattr(rt.pipeline.outbox, "send", lambda *a, **k: "wamid.test")
    return sent


def test_guest_confirm_points_the_guest_at_the_seller_console(
    guest_rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = record_deliveries(guest_rt, monkeypatch)
    order_id, confirmed = place_and_confirm(guest_rt)
    assert not released(confirmed, "owner_card")
    waits = [r.message for r in released(confirmed, "seller_wait")]
    assert [m.to for m in waits] == [GUEST]
    assert order_id in waits[0].text
    assert "https://desk.example/console/queue" in waits[0].text  # Hinglish order, Hinglish reply
    assert "sabke liye khula" in waits[0].text
    order = guest_rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.AWAITING_OWNER_APPROVAL
    approved = seller_decides(guest_rt, order_id)
    assert released(approved, "confirmation")
    # Nothing about a guest order reaches the real owner's WhatsApp, notes included.
    assert (REAL_OWNER, "whatsapp") not in sent
    assert (REAL_OWNER, "webchat") in sent  # the notes stay in the console's chat log
    assert (GUEST, "whatsapp") in sent


def test_seller_approves_a_guest_order_from_the_console(guest_rt: Runtime) -> None:
    order_id, _ = place_and_confirm(guest_rt)
    approved = seller_decides(guest_rt, order_id)
    order = guest_rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.APPROVED
    confirmation = released(approved, "confirmation")
    assert confirmation and confirmation[0].message.to == GUEST
    text = confirmation[0].message.text
    assert f"https://desk.example/console/orders/{order_id}" in text
    assert f"https://desk.example/orders/{order_id}.json" in text


def test_confirmation_has_no_links_without_a_public_url(
    make_runtime: Callable[..., Runtime],
) -> None:
    rt = make_runtime()
    order_id, confirmed = place_and_confirm(rt)
    wait = released(confirmed, "seller_wait")[0].message.text
    assert "seller console" in wait and "/console" not in wait
    approved = seller_decides(rt, order_id)
    assert "/orders/" not in released(approved, "confirmation")[0].message.text


def test_guest_cannot_approve_another_shops_order(guest_rt: Runtime) -> None:
    shop = next(
        c
        for c in guest_rt.world.customers
        if c.sender_tier is SenderTier.KNOWN and c.area != GUEST_AREA and c.credit_limit_paise
    )
    readback = guest_rt.pipeline.handle(inbound(shop.wa_id, "Parle-G 5 peti", channel="whatsapp"))
    confirmed = tap(guest_rt, readback, shop.wa_id)
    card = released(confirmed, "owner_card")
    assert card and card[0].message.to == REAL_OWNER
    order_id = card[0].message.order_id
    join(guest_rt)
    button = button_for(card, REAL_OWNER, 0)
    assert button is not None
    guest_rt.pipeline.handle(inbound(GUEST, button=button, channel="whatsapp"))
    order = guest_rt.store.get_order(order_id)
    assert order is not None and order.status is OrderStatus.AWAITING_OWNER_APPROVAL


def test_guest_over_limit_is_held_and_waits_for_the_seller(guest_rt: Runtime) -> None:
    join(guest_rt)
    results = send(guest_rt, "surf excel 1 kg 40 peti")
    held = released(results, "hold_notice")
    assert held and ReasonCode.CREDIT_LIMIT_EXCEEDED in held[0].message.reason_codes
    assert not released(results, "owner_card")
    assert [r.message.to for r in released(results, "seller_wait")] == [GUEST]


def test_stop_removes_the_guest(guest_rt: Runtime) -> None:
    join(guest_rt)
    results = send(guest_rt, "STOP")
    assert released(results) and "removed" in released(results)[0].message.text
    assert guest_rt.world.customer_by_wa_id(GUEST) is None
    assert send(guest_rt, "lifebuoy 1 peti") == []  # back to shared-number silence


def test_the_owner_summary_leaves_guest_orders_out(guest_rt: Runtime) -> None:
    place_and_confirm(guest_rt)
    summary = guest_rt.pipeline.handle(inbound(REAL_OWNER, "hi", channel="whatsapp"))
    assert not [r for r in summary if r.message.kind == "owner_card"]
    assert "Nothing waits for you" in summary[0].message.text


def test_rate_limited_guest_is_told_once(make_runtime: Callable[..., Runtime]) -> None:
    rt = make_runtime(guest_messages_per_hour=2)
    join(rt)
    send(rt, "hello")
    send(rt, "hello again")
    first = send(rt, "one more")
    assert len(first) == 1 and "this hour" in first[0].message.text
    assert send(rt, "and another") == []


def test_audit_never_stores_the_raw_number(guest_rt: Runtime) -> None:
    order_id, _ = place_and_confirm(guest_rt)
    seller_decides(guest_rt, order_id)
    send(guest_rt, "STOP")
    entries = guest_rt.store.audit_since(0, limit=None)
    events = {e["event"] for e in entries}
    assert {"guest_joined", "guest_left", "guest_number_removed"} <= events
    assert all(GUEST not in json.dumps(e["payload"], ensure_ascii=False) for e in entries)


# ---------------------------------------------------------------------- meta and privacy


def test_meta_reports_the_guest_demo_off_by_default(client: WebClient) -> None:
    body = client.get("/api/v1/meta").json()["guest_demo"]
    assert body["enabled"] is False and body["number"] is None
    assert body["join_text"] == "THOK demo"


def test_meta_offers_the_guest_demo_when_configured(make_runtime: Callable[..., Runtime]) -> None:
    rt = make_runtime(whatsapp_display_number="+91 99999 00000")
    rt.whatsapp = StubWhatsApp()  # type: ignore[assignment]
    with WebClient(create_app(rt.settings, runtime=rt)) as web:
        body = web.get("/api/v1/meta").json()["guest_demo"]
        page = web.get("/privacy", auth=None).text
    assert body == {
        "enabled": True,
        "number": "919999900000",
        "join_text": "THOK demo",
        "seller_code": "1234567890",
        "ttl_hours": 48,
        "credit_limit_paise": 1_500_000,
    }
    assert "guest demo" in page and "48 hours" in page


def test_meta_needs_a_whatsapp_client(make_runtime: Callable[..., Runtime]) -> None:
    rt = make_runtime(whatsapp_display_number="919999900000")
    with WebClient(create_app(rt.settings, runtime=rt)) as web:
        assert web.get("/api/v1/meta").json()["guest_demo"]["enabled"] is False


def test_the_api_never_shows_a_guest_number(make_runtime: Callable[..., Runtime]) -> None:
    rt = make_runtime()
    guest = rt.guests.join(GUEST)
    with WebClient(create_app(rt.settings, runtime=rt)) as web:
        listing = web.get("/api/v1/customers").text
        found = web.get("/api/v1/customers", params={"q": GUEST}).json()
        detail = web.get(f"/api/v1/customers/{guest.customer_id}").json()
        chat = web.get("/chat").text
    assert GUEST not in listing and GUEST not in json.dumps(detail) and GUEST not in chat
    assert found["total"] == 0
    row = next(c for c in json.loads(listing)["items"] if c["customer_id"] == guest.customer_id)
    assert row["guest"] is True and row["wa_id"] == ""


def test_a_guest_number_typed_into_the_web_chat_is_a_stranger(guest_rt: Runtime) -> None:
    join(guest_rt)
    results = guest_rt.pipeline.handle(inbound(GUEST, ORDER))  # web chat, not WhatsApp
    assert [r.message.reason_codes for r in released(results)] == [[ReasonCode.UNKNOWN_SENDER]]
    assert guest_rt.store.list_orders() == []


def test_the_welcome_mentions_repeat_only_after_an_approved_order(guest_rt: Runtime) -> None:
    first = join(guest_rt)[0].message.text
    assert "mera order kahan hai" in first and "pichhla order" not in first
    order_id, _ = place_and_confirm(guest_rt)
    seller_decides(guest_rt, order_id)
    again = released(join(guest_rt))[0].message.text
    assert "pichhla order dobara bhej do" in again


def test_meta_asks_for_the_first_greeting_when_set(make_runtime: Callable[..., Runtime]) -> None:
    rt = make_runtime(whatsapp_display_number="919999900000", guest_greetings="hi,hello")
    rt.whatsapp = StubWhatsApp()  # type: ignore[assignment]
    with WebClient(create_app(rt.settings, runtime=rt)) as web:
        assert web.get("/api/v1/meta").json()["guest_demo"]["join_text"] == "hi"
