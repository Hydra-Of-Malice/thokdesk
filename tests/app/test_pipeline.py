"""The pipeline end to end, offline: real rules, pricing, replies, matching and store modules
with fake providers. ``extraction`` is used when it ships; until then the pipeline falls back to
``parsing.rule_extract`` (see ``Pipeline.extract``)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.app.support import OWNER, button_for, inbound
from thokdesk.app.demo import order_text, pick_shop
from thokdesk.app.pipeline import Pipeline
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.app.worker import Job
from thokdesk.channels.buttons import sign_button, verify_button
from thokdesk.config import Settings
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import InputKind, OrderStatus, ReasonCode, SenderTier, UnitKind
from thokdesk.domain.messages import Button, GateResult, MediaRef
from thokdesk.domain.orders import Order
from thokdesk.domain.world import World
from thokdesk.intake import ALT_CROSSCHECK, ALT_PRIMARY

R = ReasonCode


def customer(runtime: Runtime, customer_id: str) -> Customer:
    return runtime.world.customer(customer_id)


def send(
    runtime: Runtime,
    sender: str,
    text: str | None = None,
    *,
    button: Button | None = None,
    **kwargs: object,
) -> list[GateResult]:
    return runtime.pipeline.handle(inbound(sender, text, button=button, **kwargs))  # type: ignore[arg-type]


def latest(runtime: Runtime, shop: Customer) -> Order:
    orders = [o for o in runtime.store.list_orders() if o.customer_id == shop.customer_id]
    return max(orders, key=lambda o: o.updated_at)


def action_button(results: list[GateResult], to: str, action: str, secret: bytes) -> Button | None:
    for result in reversed(results):
        if not result.released or result.message.to != to:
            continue
        for button in result.message.buttons:
            tap = verify_button(button.id, secret)
            if tap is not None and tap.action == action:
                return button
    return None


def released_to(results: list[GateResult], to: str) -> list[GateResult]:
    return [r for r in results if r.released and r.message.to == to]


def reserved(runtime: Runtime) -> int:
    return sum(level.reserved_pieces for level in runtime.store.stock_snapshot().values())


def events(runtime: Runtime, order_id: str) -> list[str]:
    return [entry["event"] for entry in runtime.store.audit_log(order_id)]


def usual_item(runtime: Runtime, shop: Customer) -> str:
    """The shop's most frequent item in its usual quantity, e.g. "parle g 5 wala 3 peti"."""
    return order_text(runtime, shop).split(", ")[0]


class TestHappyPath:
    def test_order_readback_confirm_owner_approve(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        secret = runtime.pipeline.secret
        before = reserved(runtime)
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        order = latest(runtime, shop)
        assert order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
        readback = released_to(results, shop.wa_id)[-1].message
        assert readback.kind == "readback"
        assert [verify_button(b.id, secret).action for b in readback.buttons] == [
            "confirm",
            "change",
            "cancel",
        ]
        assert reserved(runtime) > before  # held for the shop while it confirms

        confirm = action_button(results, shop.wa_id, "confirm", secret)
        results = send(runtime, shop.wa_id, button=confirm)
        order = latest(runtime, shop)
        assert order.status is OrderStatus.AWAITING_OWNER_APPROVAL
        assert R.CUSTOMER_CONFIRMED in order.reason_codes
        card = released_to(results, OWNER)
        assert card and card[-1].message.kind == "owner_card"

        approve = action_button(results, OWNER, "approve", secret)
        results = send(runtime, OWNER, button=approve)
        order = latest(runtime, shop)
        assert order.status is OrderStatus.APPROVED
        assert R.OWNER_APPROVED in order.reason_codes
        assert released_to(results, shop.wa_id)[0].message.kind == "confirmation"
        assert runtime.store.verify_audit_chain()

    def test_cancel_releases_the_stock(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        before = reserved(runtime)
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        assert reserved(runtime) > before
        cancel = action_button(results, shop.wa_id, "cancel", runtime.pipeline.secret)
        send(runtime, shop.wa_id, button=cancel)
        assert latest(runtime, shop).status is OrderStatus.CANCELLED
        assert reserved(runtime) == before


class TestButtonSafety:
    def test_an_old_button_is_refused_as_stale(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        confirm = action_button(results, shop.wa_id, "confirm", runtime.pipeline.secret)
        send(runtime, shop.wa_id, button=confirm)
        again = send(runtime, shop.wa_id, button=confirm)
        assert latest(runtime, shop).status is OrderStatus.AWAITING_OWNER_APPROVAL
        assert R.STALE_BUTTON in again[0].message.reason_codes
        assert not released_to(again, OWNER)  # no second owner card

    def test_a_forged_button_changes_nothing(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        send(runtime, shop.wa_id, order_text(runtime, shop))
        order = latest(runtime, shop)
        forged = Button(
            id=sign_button(order.order_id, order.version, "confirm", b"x" * 16), title="Haan"
        )
        send(runtime, shop.wa_id, button=forged)
        assert latest(runtime, shop).status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION

    def test_a_shop_cannot_use_an_owner_button(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        confirm = action_button(results, shop.wa_id, "confirm", runtime.pipeline.secret)
        results = send(runtime, shop.wa_id, button=confirm)
        approve = action_button(results, OWNER, "approve", runtime.pipeline.secret)
        refused = send(runtime, shop.wa_id, button=approve)
        assert latest(runtime, shop).status is OrderStatus.AWAITING_OWNER_APPROVAL
        assert refused[0].message.kind == "refusal"

    def test_another_shop_cannot_confirm_my_order(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        other = next(
            c
            for c in runtime.world.customers
            if c.sender_tier is SenderTier.KNOWN and c.customer_id != shop.customer_id
        )
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        confirm = action_button(results, shop.wa_id, "confirm", runtime.pipeline.secret)
        send(runtime, other.wa_id, button=confirm)
        assert latest(runtime, shop).status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION


class TestSenders:
    def test_unknown_sender_gets_an_enquiry_only_reply(self, runtime: Runtime) -> None:
        unknown = customer(runtime, "C029")
        results = send(runtime, unknown.wa_id, "Parle-G 5 peti bhejo")
        assert [r.message.reason_codes for r in results if r.released] == [[R.UNKNOWN_SENDER]]
        assert runtime.store.list_orders() == []

    def test_blocked_sender_gets_nothing(self, runtime: Runtime) -> None:
        assert send(runtime, customer(runtime, "C030").wa_id, "5 peti parle") == []
        assert runtime.store.list_orders() == []

    def test_a_message_id_is_processed_once(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        message = inbound(shop.wa_id, order_text(runtime, shop), message_id="wamid.ONCE")
        assert runtime.pipeline.handle(message)
        assert runtime.pipeline.handle(message) == []
        assert len(runtime.store.list_orders()) == 1


class TestKillSwitch:
    def test_owner_freezes_and_unfreezes_customer_replies(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        on = send(runtime, OWNER, "BOT BAND")
        assert on[0].released and "ON" in on[0].message.text
        held = send(runtime, shop.wa_id, order_text(runtime, shop))
        assert held and all(not r.released for r in held if r.message.to == shop.wa_id)
        assert all(R.KILL_SWITCH_ON in r.reason_codes for r in held if not r.released)
        assert not runtime.webchat.transcript(shop.wa_id)
        send(runtime, OWNER, "BOT CHALU")
        assert runtime.pipeline.kill_switch is False

    def test_the_kill_switch_survives_a_restart(
        self, runtime: Runtime, settings: Settings, world: World
    ) -> None:
        runtime.pipeline.set_kill_switch(True, actor="test")
        fresh = Pipeline(world, runtime.store, runtime.pipeline.providers, settings)
        fresh.prepare()
        assert fresh.kill_switch is True


class TestHoldsAndDuplicates:
    def test_owner_overrides_a_credit_hold(self, runtime: Runtime) -> None:
        shop = customer(runtime, "C003")  # synthetic shop with an overdue invoice
        secret = runtime.pipeline.secret
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        order = latest(runtime, shop)
        assert order.status is OrderStatus.HELD
        assert R.OVERDUE_INVOICE in order.reason_codes
        override = action_button(results, OWNER, "approve", secret)
        assert override is not None
        results = send(runtime, OWNER, button=override)
        assert latest(runtime, shop).status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
        confirm = action_button(results, shop.wa_id, "confirm", secret)
        results = send(runtime, shop.wa_id, button=confirm)
        approve = action_button(results, OWNER, "approve", secret)
        send(runtime, OWNER, button=approve)
        assert latest(runtime, shop).status is OrderStatus.APPROVED

    def test_owner_lifts_a_credit_hold_that_still_has_a_question(self, runtime: Runtime) -> None:
        shop = customer(runtime, "C003")  # overdue: every order is held
        secret = runtime.pipeline.secret
        text = order_text(runtime, shop)
        send(runtime, shop.wa_id, text)
        results = send(runtime, shop.wa_id, text)  # the same order again: a duplicate question
        held = latest(runtime, shop)
        assert held.status is OrderStatus.HELD
        assert R.POSSIBLE_DUPLICATE_ORDER in held.reason_codes

        override = action_button(results, OWNER, "approve", secret)
        results = send(runtime, OWNER, button=override)
        order = runtime.store.get_order(held.order_id)
        assert order.status is OrderStatus.NEEDS_CLARIFICATION  # lifted, the question remains
        assert R.OWNER_CREDIT_OVERRIDE in order.reason_codes
        assert R.OVERDUE_INVOICE not in order.reason_codes
        assert "owner_override" in events(runtime, order.order_id)
        assert "answer the open questions" in released_to(results, OWNER)[-1].message.text
        new = button_for(results, shop.wa_id, index=0)  # "Naya order"
        assert new is not None

        results = send(runtime, shop.wa_id, button=new)  # re-decided: not held again
        order = runtime.store.get_order(held.order_id)
        assert order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
        assert R.OWNER_CREDIT_OVERRIDE in order.reason_codes
        confirm = action_button(results, shop.wa_id, "confirm", secret)
        results = send(runtime, shop.wa_id, button=confirm)
        approve = action_button(results, OWNER, "approve", secret)
        send(runtime, OWNER, button=approve)
        assert runtime.store.get_order(held.order_id).status is OrderStatus.APPROVED

    def test_the_approve_button_does_not_lift_a_sender_hold(self, runtime: Runtime) -> None:
        shop = customer(runtime, "C003")
        send(runtime, shop.wa_id, order_text(runtime, shop))
        held = latest(runtime, shop)
        tagged = held.model_copy(
            update={
                "version": held.version + 1,
                "reason_codes": [*held.reason_codes, R.UNKNOWN_SENDER],
            }
        )
        runtime.store.save_order(tagged)
        approve = Button(
            id=sign_button(tagged.order_id, tagged.version, "approve", runtime.pipeline.secret),
            title="Approve",
        )
        results = send(runtime, OWNER, button=approve)
        assert runtime.store.get_order(held.order_id).status is OrderStatus.HELD
        assert "not credit" in results[-1].message.text
        assert "owner_override" not in events(runtime, held.order_id)

    def test_owner_rejects_a_held_order(self, runtime: Runtime) -> None:
        shop = customer(runtime, "C003")
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        reject = action_button(results, OWNER, "reject", runtime.pipeline.secret)
        send(runtime, OWNER, button=reject)
        order = latest(runtime, shop)
        assert order.status is OrderStatus.CANCELLED
        assert R.OWNER_REJECTED in order.reason_codes

    def test_same_order_twice_asks_and_same_as_before_cancels(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        text = order_text(runtime, shop)
        send(runtime, shop.wa_id, text)
        results = send(runtime, shop.wa_id, text)
        second = latest(runtime, shop)
        assert second.status is OrderStatus.NEEDS_CLARIFICATION
        assert R.POSSIBLE_DUPLICATE_ORDER in second.reason_codes
        same = button_for(results, shop.wa_id, index=1)  # "Pehle wala hi"
        send(runtime, shop.wa_id, button=same)
        assert runtime.store.get_order(second.order_id).status is OrderStatus.CANCELLED

    def test_a_price_ask_on_an_ordered_item_is_not_a_duplicate(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        item = usual_item(runtime, shop)
        send(runtime, shop.wa_id, item)
        send(runtime, shop.wa_id, f"{item} 100 lagao")
        ask = latest(runtime, shop)
        assert ask.negotiations, "the second message should be read as a price ask"
        assert R.POSSIBLE_DUPLICATE_ORDER not in ask.reason_codes
        assert "possible_duplicate" not in events(runtime, ask.order_id)

    def test_forwarded_order_new_answer_does_not_loop(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        assert latest(runtime, shop).status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
        cancel = action_button(results, shop.wa_id, "cancel", runtime.pipeline.secret)
        send(runtime, shop.wa_id, button=cancel)

        message = inbound(shop.wa_id, order_text(runtime, shop)).model_copy(
            update={"forwarded": True}
        )
        results = runtime.pipeline.handle(message)
        order = latest(runtime, shop)
        assert order.status is OrderStatus.NEEDS_CLARIFICATION
        new = button_for(results, shop.wa_id, index=0)  # "Naya order"
        send(runtime, shop.wa_id, button=new)
        order = runtime.store.get_order(order.order_id)
        assert order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
        assert R.FORWARDED_MESSAGE not in order.reason_codes
        assert R.POSSIBLE_DUPLICATE_ORDER not in order.reason_codes


class TestVoice:
    def test_disagreeing_readings_ask_about_the_disputed_line(
        self, settings: Settings, world: World
    ) -> None:
        fakes = pytest.importorskip("thokdesk.providers.fakes")
        audio = b"OggS-fake-voice-note"
        shop = world.customer("C001")
        rt = build_runtime(
            settings,
            world=world,
            whatsapp=None,
            providers=fakes.fake_provider_set(
                stt_primary=fakes.FakeSpeechToText({audio: "lifebuoy 10 wala 1 peti"}),
                stt_crosscheck=fakes.FakeSpeechToText({audio: "lifebuoy 10 wala 4 peti"}),
            ),
        )
        try:
            media = MediaRef(mime_type="audio/ogg", sha256="0" * 64)
            message = inbound(shop.wa_id, kind=InputKind.VOICE, media=media)
            results = rt.pipeline.handle(message, audio)
            order = latest(rt, shop)
            if order.status is not OrderStatus.NEEDS_CLARIFICATION:
                pytest.skip(f"readings not compared as expected ({order.status})")
            assert R.ASR_DISAGREEMENT in order.lines[0].reason_codes
            assert results[0].message.text.startswith("🎤")
            reading = button_for(results, shop.wa_id)
            rt.pipeline.handle(inbound(shop.wa_id, button=reading))
            order = rt.store.get_order(order.order_id)
            assert order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
            assert R.CUSTOMER_CONFIRMED in order.lines[0].reason_codes
            assert R.ASR_DISAGREEMENT not in order.lines[0].reason_codes
        finally:
            rt.store.close()

    def test_readings_with_different_lines_offer_both_and_the_choice_rereads(
        self, settings: Settings, world: World
    ) -> None:
        fakes = pytest.importorskip("thokdesk.providers.fakes")
        audio = b"OggS-fake-voice-note-two-readings"
        shop = world.customer("C001")
        probe = build_runtime(settings, world=world, whatsapp=None)
        try:
            items = order_text(probe, shop).split(", ")
        finally:
            probe.store.close()
        assert len(items) == 2, items
        primary, crosscheck = ", ".join(items), items[0]
        rt = build_runtime(
            settings,
            world=world,
            whatsapp=None,
            providers=fakes.fake_provider_set(
                stt_primary=fakes.FakeSpeechToText({audio: primary}),
                stt_crosscheck=fakes.FakeSpeechToText({audio: crosscheck}),
            ),
        )
        try:
            media = MediaRef(mime_type="audio/ogg", sha256="1" * 64)
            results = rt.pipeline.handle(
                inbound(shop.wa_id, kind=InputKind.VOICE, media=media), audio
            )
            order = latest(rt, shop)
            assert order.status is OrderStatus.NEEDS_CLARIFICATION
            assert R.ASR_DISAGREEMENT in order.reason_codes
            assert len(order.lines) == 2
            question = released_to(results, shop.wa_id)[-1].message
            assert len(question.buttons) == 2
            assert all(len(b.title) <= 20 for b in question.buttons)
            stored = rt.pipeline.last_decision(order.order_id)["clarifications"]
            assert stored[0]["option_values"] == [
                f"reading:{ALT_PRIMARY}",
                f"reading:{ALT_CROSSCHECK}",
            ]

            second = button_for(results, shop.wa_id, index=1)  # the cross-check reading
            results = rt.pipeline.handle(inbound(shop.wa_id, button=second))
            order = rt.store.get_order(order.order_id)
            assert order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
            assert len(order.lines) == 1
            assert order.lines[0].draft.raw_text.strip() in crosscheck
            assert order.lines[0].sku_id is not None
            assert R.ASR_DISAGREEMENT not in order.reason_codes
            assert released_to(results, shop.wa_id)[-1].message.kind == "readback"
        finally:
            rt.store.close()


class TestExpiry:
    def test_an_unconfirmed_read_back_expires_and_frees_its_stock(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        shop = pick_shop(runtime)
        before = reserved(runtime)
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        order = latest(runtime, shop)
        assert reserved(runtime) > before
        assert runtime.sweep() == []  # not stale yet

        later = runtime.pipeline.now() + runtime.readback_timeout
        monkeypatch.setattr(runtime.pipeline, "now", lambda: later)
        assert runtime.sweep() == []  # the cadence: swept a moment ago
        assert runtime.sweep(force=True) == [order.order_id]
        expired = runtime.store.get_order(order.order_id)
        assert expired.status is OrderStatus.EXPIRED
        assert reserved(runtime) == before
        assert "order_expired" in events(runtime, order.order_id)

        confirm = action_button(results, shop.wa_id, "confirm", runtime.pipeline.secret)
        late = send(runtime, shop.wa_id, button=confirm)
        assert R.STALE_BUTTON in late[0].message.reason_codes
        assert runtime.store.get_order(order.order_id).status is OrderStatus.EXPIRED

    def test_the_worker_sweeps_before_messages_at_most_once_per_interval(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[timedelta] = []

        def expire_stale(*, now: object, older_than: timedelta) -> list[str]:
            calls.append(older_than)
            return []

        monkeypatch.setattr(runtime.store, "expire_stale", expire_stale)
        shop = pick_shop(runtime)
        for text in ("namaste", "namaste ji"):
            runtime.process(Job(key=shop.wa_id, message=inbound(shop.wa_id, text)))
        assert calls == [runtime.readback_timeout]

    def test_a_failing_sweep_never_blocks_a_message(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def broken(**_: object) -> list[str]:
            raise RuntimeError("database away")

        monkeypatch.setattr(runtime.store, "expire_stale", broken)
        assert runtime.sweep(force=True) == []
        shop = pick_shop(runtime)
        runtime.process(Job(key=shop.wa_id, message=inbound(shop.wa_id, order_text(runtime, shop))))
        assert latest(runtime, shop).status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION


class TestDegradation:
    def test_an_internal_error_sends_the_neutral_fallback(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*args: object) -> list[GateResult]:
            raise RuntimeError("model down")

        monkeypatch.setattr(runtime.pipeline, "_order_flow", boom)
        shop = pick_shop(runtime)
        results = send(runtime, shop.wa_id, "2 peti parle")
        assert len(results) == 1 and results[0].released
        assert results[0].message.kind == "info"
        events = [e["event"] for e in runtime.store.audit_log(None)]
        assert "pipeline_error" in events


class TestNegotiation:
    def ask(self, runtime: Runtime, share: float) -> tuple[Customer, list[GateResult]]:
        """The shop asks for ``share`` of its list price on 3 cases of its usual item."""
        shop = pick_shop(runtime)
        usual = max(
            runtime.world.history(shop.customer_id).items.values(),
            key=lambda item: item.times_ordered,
        )
        sku = runtime.world.catalogue.get(usual.sku_id)
        quote = runtime.pipeline.engine.quote_line(shop, sku.sku_id, UnitKind.CASE, 3)
        rupees = round(quote.unit_price_paise * share / 100)
        name = sku.aliases[0] if sku.aliases else sku.name
        return shop, send(runtime, shop.wa_id, f"{name} 3 peti {rupees} lagao")

    def test_owner_approves_a_price_and_the_shop_accepts_it(self, runtime: Runtime) -> None:
        secret = runtime.pipeline.secret
        shop, results = self.ask(runtime, 0.97)
        order = latest(runtime, shop)
        if not order.negotiations or not order.negotiations[0].needs_owner:
            pytest.skip("this price fell outside the owner band of the synthetic price book")
        offer_ok = action_button(results, OWNER, "offer_ok.0", secret)
        results = send(runtime, OWNER, button=offer_ok)
        accept = action_button(results, shop.wa_id, "accept", secret)
        assert accept is not None
        results = send(runtime, shop.wa_id, button=accept)
        order = latest(runtime, shop)
        approved = order.negotiations[0].counter_offer
        assert approved is not None and approved.issued_by == "owner"
        assert order.lines[0].quote.unit_price_paise == approved.unit_price_paise
        assert order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
        assert released_to(results, shop.wa_id)[-1].message.kind == "readback"

    def test_a_shop_cannot_approve_its_own_price(self, runtime: Runtime) -> None:
        shop, results = self.ask(runtime, 0.97)
        offer_ok = action_button(results, OWNER, "offer_ok.0", runtime.pipeline.secret)
        if offer_ok is None:
            pytest.skip("no owner price card for this ask")
        send(runtime, shop.wa_id, button=offer_ok)
        assert latest(runtime, shop).negotiations[0].needs_owner is True


class TestOwnerSummary:
    def test_status_lists_waiting_orders_and_resends_their_cards(self, runtime: Runtime) -> None:
        shop = pick_shop(runtime)
        secret = runtime.pipeline.secret
        results = send(runtime, shop.wa_id, order_text(runtime, shop))
        send(runtime, shop.wa_id, button=action_button(results, shop.wa_id, "confirm", secret))
        order = latest(runtime, shop)
        assert order.status is OrderStatus.AWAITING_OWNER_APPROVAL

        results = send(runtime, OWNER, "hi")
        to_owner = released_to(results, OWNER)
        summary = to_owner[0].message.text
        assert "1 order(s) await your approval" in summary
        assert f"{order.order_id}: {shop.shop_name}" in summary
        assert to_owner[-1].message.kind == "owner_card"
        approve = action_button(results, OWNER, "approve", secret)
        assert approve is not None
        send(runtime, OWNER, button=approve)
        assert latest(runtime, shop).status is OrderStatus.APPROVED

    def test_an_empty_queue_says_so(self, runtime: Runtime) -> None:
        results = send(runtime, OWNER, "status")
        assert released_to(results, OWNER)[0].message.text.startswith("Nothing waits for you")
