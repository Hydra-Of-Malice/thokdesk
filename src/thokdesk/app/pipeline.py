"""The orchestrator: one inbound message in, guarded replies out.

``Pipeline.handle`` wires every module in the order fixed by ``docs/module-contracts.md``:
claim/dedupe -> sender tier -> button taps -> intake -> extraction (both voice readings) ->
duplicate fingerprint -> matching -> rules + price engine -> negotiation -> replies -> outbound
gate -> store + audit -> send. Sibling modules are imported lazily, so this file imports cleanly
while they are being built, and any failure degrades to a neutral "team will reply" notice.

Language models never choose a SKU, a quantity or a price here; they only read and phrase.
Every rendered message (customer replies and owner cards) passes the ``OutboundGate``; owner
cards use a gate without the kill switch so the owner can always act. Short fixed notes to the
owner (acknowledgements, counts) are internal and skip the gate.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from thokdesk.app import notices
from thokdesk.app.approvals import ButtonFlow, action_name, canonical
from thokdesk.app.demo_menu import (
    BUTTON_PREFIX,
    ROLE,
    SELLER,
    SELLER_CODE,
    SELLER_SHOP,
    SHOP,
    SHOPS,
    STOREFRONTS,
    DemoMenu,
    shop_items,
)
from thokdesk.app.guests import GuestDesk, GuestsFull, order_links, seller_wait, welcome
from thokdesk.app.lazy import mod
from thokdesk.app.master_data import MasterDataError
from thokdesk.app.metering import ACTIVE as ACTIVE_CALLS
from thokdesk.app.metering import EVENT as MODEL_CALLS_EVENT
from thokdesk.app.metering import CallLog, meter
from thokdesk.app.negotiation import NegotiationFlow
from thokdesk.app.order_ops import bump_version, decision_from, dedupe, new_order_id
from thokdesk.app.order_status import (
    ANSWERED,
    is_status_question,
    reply_language,
    status_text,
)
from thokdesk.app.outbox import Outbox
from thokdesk.app.records import decision_facts, record_readings
from thokdesk.app.storefronts import filter_orders_by_storefront, storefronts_of
from thokdesk.channels.buttons import sign_button, verify_button
from thokdesk.config import Settings
from thokdesk.domain.customers import Customer, LedgerSummary
from thokdesk.domain.enums import (
    InputKind,
    Intent,
    Language,
    OrderAction,
    OrderStatus,
    ReasonCode,
    SenderTier,
)
from thokdesk.domain.messages import Button, GateResult, InboundMessage, OutboundMessage
from thokdesk.domain.orders import (
    Clarification,
    Decision,
    ExtractionResult,
    Order,
    OrderLine,
    OrderLineDraft,
)
from thokdesk.domain.pricing import Offer
from thokdesk.domain.world import World
from thokdesk.parsing.text import normalize
from thokdesk.pricing import PriceEngine, format_inr
from thokdesk.providers.base import ProviderSet
from thokdesk.rules.policy import RulesPolicy

log = logging.getLogger(__name__)

_NOTICE_FOR_INTENT = {
    Intent.GREETING: "greeting",
    Intent.CONFIRM: "use_buttons",
    Intent.CANCEL: "use_buttons",
    Intent.CHANGE: "use_buttons",
    Intent.PRICE_ASK: "price_which_item",
}
_SPOKEN_KINDS = frozenset(
    {"readback", "clarification", "hold_notice", "confirmation", "negotiation"}
)
"""Replies worth a voice note; receipts and plain notices stay text only."""
OWNER_LIST_MAX = 5
"""Orders listed by name in the owner's WhatsApp summary."""
OWNER_CARDS_MAX = 3
"""Approval cards re-sent with the summary, newest first, so the owner can tap them in chat."""
_KILL_ON = frozenset({"bot band", "bot bandh", "stop bot", "kill switch on", "freeze"})
_KILL_OFF = frozenset({"bot chalu", "start bot", "kill switch off", "unfreeze"})

Signer = Callable[[str, int, str], str]


def hash_id(value: str) -> str:
    """Short stable hash of a phone number or BSUID, for logs (DPDP: no raw numbers)."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


@dataclass(slots=True)
class _PolicyState:
    world: World
    rules: RulesPolicy
    engine: PriceEngine | None = None


class Pipeline:
    """Process one inbound message end to end and return the outbound gate results."""

    def __init__(
        self,
        world: World,
        store: Any,
        providers: ProviderSet,
        settings: Settings,
        *,
        outbox: Outbox | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self._timer: Callable[[], float] = time.perf_counter
        # Every provider call made while a message is handled is timed (app.metering).
        self.providers = meter(providers, timer=lambda: self._timer())
        self.settings = settings
        self.outbox = outbox
        self.on_order_approved: Callable[[Order], None] | None = None
        self.kill_switch = settings.thokdesk_kill_switch
        self._kill_lock = threading.Lock()
        self._kill_touched = False
        self.secret = settings.button_hmac_secret.encode("utf-8")
        self._clock = clock or (lambda: datetime.now(tz=UTC))
        self._policy = _PolicyState(world, RulesPolicy())
        # Held by everything that publishes a new world (owner settings, master data), so two
        # owner edits never publish from the same stale copy.
        self.policy_lock = threading.RLock()
        self._active_policy: ContextVar[_PolicyState | None] = ContextVar(
            "active_policy", default=None
        )
        # True while a guest demo sender's message is handled: owner notes stay off WhatsApp.
        self._guest_turn_var: ContextVar[bool] = ContextVar("guest_turn", default=False)
        # True while a voice note is handled: released replies may also be spoken (VOICE_REPLIES).
        self._voice_turn_var: ContextVar[bool] = ContextVar("voice_turn", default=False)
        self._components: dict[str, Any] = {}
        self._components_lock = threading.RLock()
        self._stock_lock = threading.Lock()
        self._order_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._order_locks_lock = threading.Lock()
        self.guests: GuestDesk | None = None  # set by the runtime (guest WhatsApp demo)
        self.menu: DemoMenu | None = None  # set by the runtime (buyer / seller demo menu)
        self.buttons = ButtonFlow(self)
        self.negotiation = NegotiationFlow(self)

    # ------------------------------------------------------------------ components

    def now(self) -> datetime:
        """Current time (timezone-aware UTC) from the injected clock; shared with the engine."""
        return self._clock()

    def _component(self, name: str, factory: Callable[[], Any]) -> Any:
        with self._components_lock:
            if name not in self._components:
                self._components[name] = factory()
            return self._components[name]

    def _price_engine(self, world: World) -> PriceEngine:
        return PriceEngine(
            world.price_book,
            world.catalogue,
            offer_secret=self.settings.offer_hmac_secret.encode("utf-8"),
            now=self.now,
        )

    @property
    def world(self) -> World:
        """The world for the current message, or the latest one outside message handling."""
        return (self._active_policy.get() or self._policy).world

    @property
    def engine(self) -> PriceEngine:
        """The deterministic price engine for the current policy snapshot."""
        state = self._active_policy.get() or self._policy
        with self._components_lock:
            if state.engine is None:
                state.engine = self._price_engine(state.world)
            return state.engine

    @property
    def rules_policy(self) -> RulesPolicy:
        """The decision thresholds for the current policy snapshot."""
        return (self._active_policy.get() or self._policy).rules

    def refresh_policies(self, world: World, rules: RulesPolicy) -> None:
        """Publish owner policy changes for new messages in one snapshot."""
        with self._components_lock:
            engine = (
                self._policy.engine if world.price_book is self._policy.world.price_book else None
            )
            self._policy = _PolicyState(world, rules, engine)

    def _verify_offer(self, offer: Offer) -> bool:
        return self.engine.verify_offer(offer)

    @property
    def matcher(self) -> Any:
        """The ``matching.Matcher`` over the catalogue index (built once), with the calibrator
        fitted for this provider mode (``<calibration_dir>/default.json`` live, ``fake.json``
        offline) and its dev-chosen threshold. Without that file: the hand-set prior and
        ``match_accept_threshold`` (``load_calibrator`` logs a warning)."""

        def build() -> Any:
            matching = mod("matching")
            index = matching.CatalogueIndex(self.world.catalogue, embedder=self.providers.embedder)
            arm = "default" if self.settings.thokdesk_provider_mode == "live" else "fake"
            calibrator = matching.load_calibrator(self.settings.calibration_dir, arm)
            threshold = self.settings.match_accept_threshold
            if calibrator is not None and calibrator.threshold is not None:
                threshold = calibrator.threshold
            return matching.Matcher(
                index,
                reranker=self.providers.reranker,
                calibrator=calibrator,
                accept_threshold=threshold,
                ambiguity_margin=self.settings.match_ambiguity_margin,
            )

        return self._component("matcher", build)

    def gate(self, *, owner: bool = False) -> Any:
        """The ``replies.OutboundGate``: with the current kill switch for customers, without it
        for owner cards (the owner must still get cards while customers are frozen)."""
        kill = False if owner else self.kill_switch

        def build() -> Any:
            replies = mod("replies")
            checker = replies.CommitmentChecker(
                self.world.catalogue, verify_offer=self._verify_offer
            )
            return replies.OutboundGate(checker, self.providers.guard, kill_switch=kill)

        return self._component(f"gate:{kill}", build)

    @property
    def keyterms(self) -> list[str]:
        """Brand names and first aliases, to bias speech recognition toward the catalogue."""

        def build() -> list[str]:
            terms: list[str] = []
            for sku in self.world.catalogue.skus:
                terms.append(sku.brand)
                terms.extend(sku.aliases[:1])
            return dedupe(t for t in terms if t)[:100]

        return self._component("keyterms", build)

    def signer(self, remap: dict[str, str] | None = None) -> Signer:
        """A ``replies`` button signer. ``remap`` renames actions, e.g. ``approve`` to
        ``offer_ok.0`` on a price-request card."""

        def sign(order_id: str, version: int, action: str) -> str:
            return sign_button(order_id, version, (remap or {}).get(action, action), self.secret)

        return sign

    def prepare(self) -> None:
        """Build the heavy components now and restore the kill switch from the audit log."""
        _ = self.engine, self.matcher, self.keyterms
        self.gate()
        self.restore_kill_switch()

    def restore_kill_switch(self) -> None:
        """Restore the kill switch from the newest ``kill_switch`` audit entry, unless it was
        already set in this process (a toggle during warm-up must not be overwritten)."""
        with self._kill_lock:
            if self._kill_touched:
                return
            entries = self.store.audit_since(0, limit=None, events=["kill_switch"])
            if entries:
                self.kill_switch = bool(entry_payload(entries[-1]).get("on")) or self.kill_switch

    # ------------------------------------------------------------------ identities

    @property
    def owner_id(self) -> str:
        """The owner's WhatsApp id, or ``"owner"`` for the web-chat owner persona."""
        return self.settings.owner_wa_id or "owner"

    def is_owner(self, sender_id: str) -> bool:
        """True if ``sender_id`` is the distributor owner."""
        return sender_id == self.owner_id

    def handles_sender(self, sender_id: str, text: str | None = None) -> bool:
        """False when the number is shared (``THOKDESK_SHARED_NUMBER``) and the sender is neither
        the owner nor a registered, unblocked customer, and ``text`` is not the guest demo's
        join word: another inbox owns that conversation."""
        if not self.settings.thokdesk_shared_number or self.is_owner(sender_id):
            return True
        customer = self.world.customer_by_wa_id(sender_id)
        if customer is not None and customer.sender_tier not in (
            SenderTier.UNKNOWN,
            SenderTier.BLOCKED,
        ):
            return True
        if self.menu_on and self.menu is not None and self.menu.has(sender_id):
            return True
        return self.guests is not None and self.guests.is_join(text)

    @property
    def menu_on(self) -> bool:
        """True when the WhatsApp buyer / seller demo menu runs (the guest demo is on)."""
        return self.menu is not None and self.guests is not None and self.guests.enabled

    def is_guest_order(self, order: Order) -> bool:
        """True for an order placed by a guest demo shop (see ``app.guests``)."""
        if self.guests is None:
            return False
        customer = next(
            (c for c in self.world.customers if c.customer_id == order.customer_id), None
        )
        return self.guests.is_guest(customer)

    def owner_channel(self, origin: str) -> str:
        """Owner messages go to WhatsApp only when the conversation is on WhatsApp and both the
        client and the owner's number are configured; otherwise to the web chat."""
        live = self.outbox is not None and self.outbox.whatsapp_enabled
        if origin == "whatsapp" and live and self.settings.owner_wa_id:
            return "whatsapp"
        return "webchat"

    def order_lock(self, order_id: str) -> threading.Lock:
        """A per-order lock so a customer tap and an owner tap cannot interleave."""
        with self._order_locks_lock:
            return self._order_locks[order_id]

    # ------------------------------------------------------------------ entry point

    def handle(
        self,
        message: InboundMessage,
        media_bytes: bytes | None = None,
        *,
        already_claimed: bool = False,
    ) -> list[GateResult]:
        """Process ``message`` once. Returns every gate result (released or held).

        ``already_claimed`` is set by the webhook, which claims the WhatsApp message id itself
        before acknowledging Meta.
        """
        if not already_claimed and not self.store.claim_message(message.message_id):
            self.audit(
                "duplicate_message",
                {"message_id": message.message_id, "reason": ReasonCode.DUPLICATE_MESSAGE},
            )
            return []
        self.audit("inbound", inbound_payload(message))
        policy = self._active_policy.set(self._policy)
        guest_turn = self._guest_turn_var.set(False)
        voice_turn = self._voice_turn_var.set(message.kind is InputKind.VOICE)
        calls = CallLog()
        metering = ACTIVE_CALLS.set(calls)
        started = self._timer()
        results: list[GateResult] = []
        try:
            results = self._route(message, media_bytes)
        except Exception as exc:
            log.exception("pipeline failed for message %s", message.message_id)
            self.audit(
                "pipeline_error",
                {"message_id": message.message_id, "error": f"{type(exc).__name__}: {exc}"},
            )
            if self.is_owner(message.sender_id):
                results = self.owner_note(
                    f"Could not process that ({type(exc).__name__}).",
                    order_id=None,
                    channel=message.channel,
                )
            elif message.channel == "whatsapp" and not self.handles_sender(
                message.sender_id, message.text
            ):
                results = []
            else:
                results = self.notify("fallback", message, self.language_of(message))
        finally:
            ACTIVE_CALLS.reset(metering)
            self._voice_turn_var.reset(voice_turn)
            self._guest_turn_var.reset(guest_turn)
            self._active_policy.reset(policy)
        self._audit_model_calls(message, calls, results, self._timer() - started)
        return results

    def _audit_model_calls(
        self,
        message: InboundMessage,
        calls: CallLog,
        results: list[GateResult],
        seconds: float,
    ) -> None:
        """One ``model_calls`` entry per message that used a model: each call's model, time and
        outcome, the time the desk took, and the first reply the sender got."""
        if not calls.calls:
            return
        replies = [
            r.message
            for r in results
            if r.released and r.message.to == message.sender_id and r.message.kind != "info"
        ]
        order_id = next((r.message.order_id for r in results if r.message.order_id), None)
        try:
            self.audit(
                MODEL_CALLS_EVENT,
                {
                    "message_id": message.message_id,
                    "kind": message.kind,
                    "handle_ms": round(seconds * 1000, 1),
                    "first_reply": replies[0].kind if replies else None,
                    "calls": [c.as_dict() for c in calls.calls],
                },
                order_id=order_id,
            )
        except Exception:
            log.exception("could not record model calls for %s", message.message_id)

    def _owner_in_menu(self, message: InboundMessage) -> bool:
        """True when the owner's WhatsApp message belongs to the demo menu: a "hi", or any
        message while the owner is in it (trying the buyer or seller side)."""
        if message.channel != "whatsapp" or not self.menu_on or self.menu is None:
            return False
        assert self.guests is not None
        if message.kind is InputKind.TEXT and self.guests.is_join(message.text):
            return True
        return self.menu.get(message.sender_id) is not None

    def _route(self, message: InboundMessage, media_bytes: bytes | None) -> list[GateResult]:
        if self.is_owner(message.sender_id) and not self._owner_in_menu(message):
            if message.kind is InputKind.BUTTON:
                return self.buttons.handle(message, None)
            return self._owner_text(message)
        if message.channel == "whatsapp" and not self.handles_sender(
            message.sender_id, message.text
        ):
            self.audit("shared_number_skip", {"sender": hash_id(message.sender_id)})
            return []
        customer = self.world.customer_by_wa_id(message.sender_id)
        if customer is not None and customer.sender_tier is SenderTier.BLOCKED:
            self.audit(
                "blocked_sender",
                {"sender": hash_id(message.sender_id), "reason": ReasonCode.BLOCKED_SENDER},
            )
            return []
        if message.channel == "whatsapp" and self.menu_on:
            routed = self._demo_menu(message, customer)
            if isinstance(routed, list):
                return routed
            if routed is not None:
                message = routed
            customer = self.world.customer_by_wa_id(message.sender_id)
        if customer is None or customer.sender_tier is SenderTier.UNKNOWN:
            if (
                message.channel == "whatsapp"
                and self.guests is not None
                and self.guests.is_join(message.text)
            ):
                self._guest_turn_var.set(True)
                joined = self._guest_join(message)
                if joined is not None:
                    return joined
            self.audit(
                "unknown_sender",
                {"sender": hash_id(message.sender_id), "reason": ReasonCode.UNKNOWN_SENDER},
            )
            return self.reason_notice(ReasonCode.UNKNOWN_SENDER, message, self.language_of(message))
        if self.guests is not None and self.guests.is_guest(customer):
            if message.channel != "whatsapp":
                # A guest number exists only on WhatsApp: typed into the web chat it is a stranger.
                return self.reason_notice(
                    ReasonCode.UNKNOWN_SENDER, message, self.language_of(message)
                )
            self._guest_turn_var.set(True)
            held = self._guest_turn(message, customer)
            if held is not None:
                return held
        if message.kind is InputKind.BUTTON:
            return self.buttons.handle(message, customer)
        if message.kind is InputKind.TEXT and not (message.text or "").strip():
            return self.notify("unsupported", message, customer.preferred_language)
        return self._order_flow(message, media_bytes, customer)

    # ------------------------------------------------------------------ demo menu

    def _demo_menu(
        self, message: InboundMessage, customer: Customer | None
    ) -> list[GateResult] | InboundMessage | None:
        """The buyer / seller menu on WhatsApp (see ``app.demo_menu``). Returns the replies, a
        rewritten message for the order flow (item numbers turned into words), or ``None`` to
        let the message through unchanged."""
        assert self.menu is not None and self.guests is not None
        menu, sender = self.menu, message.sender_id
        is_text = message.kind is InputKind.TEXT
        if is_text and self.guests.is_join(message.text):
            menu.start(sender)
            return self._role_prompt(message)
        session = menu.get(sender)
        if session is None:
            return None
        payload = message.button_payload or ""
        if message.kind is InputKind.BUTTON and payload.startswith(BUTTON_PREFIX):
            pick = payload[len(BUTTON_PREFIX) :]
        else:
            pick = menu.choice(message.text) if is_text else ""
        if (
            is_text
            and menu.is_exit(message.text)
            and not (session.mode == SELLER_SHOP and pick == "0")  # "0" is "All shops" there
        ):
            menu.start(sender)
            return self._role_prompt(message)
        if session.mode == ROLE:
            if pick in {"1", "buyer"}:
                return self._menu_buyer(message)
            if pick in {"3", "owner"} and self.is_owner(sender):
                menu.forget(sender)
                return self._owner_summary(message.channel)
            if pick in {"2", "seller"}:
                if menu.is_seller(sender):
                    return self._seller_enter(message)
                menu.set_mode(sender, SELLER_CODE)
                return self._menu_reply(message, *menu.code_prompt())
            return self._role_prompt(message)
        if session.mode == SELLER_CODE:
            if is_text and menu.login(sender, message.text or ""):
                self.audit("demo_seller_login", {"sender": hash_id(sender)})
                return self._seller_enter(message)
            if is_text:
                return self._menu_reply(message, *menu.wrong_code())
            return self._menu_reply(message, *menu.code_prompt())
        if session.mode == SELLER_SHOP:
            if message.kind is InputKind.BUTTON and not payload.startswith(BUTTON_PREFIX):
                return self._seller_tap(message)
            chosen = menu.seller_shop_pick(pick)
            if chosen is None:
                return self._menu_reply(message, *menu.seller_shop_text())
            menu.set_seller_shop(sender, chosen)
            menu.set_mode(sender, SELLER)
            return self._seller_dashboard(message)
        if session.mode == SELLER:
            if pick == "shop":
                return self._seller_ask_shop(message)
            if message.kind is InputKind.BUTTON:
                return self._seller_tap(message)
            return self._seller_dashboard(message)
        if session.mode == SHOPS:
            if pick.isdigit() and 1 <= int(pick) <= len(STOREFRONTS):
                menu.set_mode(sender, SHOP, shop=int(pick))
                return self._shop_list(message, int(pick), customer)
            if pick.isdigit():
                return self._menu_reply(message, *menu.shops_text())
            return None  # an order in words, a voice note or a photo goes straight through
        if session.mode == SHOP and is_text and customer is not None and session.shop:
            items = shop_items(STOREFRONTS[session.shop - 1], self.world, self.engine, customer)
            words = menu.picks(message.text, items)
            if words:
                return message.model_copy(update={"text": words})
        return None

    def _menu_reply(
        self,
        message: InboundMessage,
        text: str,
        allowances: Any,
        buttons: list[tuple[str, str]] | None = None,
    ) -> list[GateResult]:
        out = OutboundMessage(
            to=message.sender_id,
            text=text,
            language=Language.ENGLISH,
            kind="menu",
            buttons=[
                Button(id=f"{BUTTON_PREFIX}{key}", title=title) for title, key in buttons or []
            ],
        )
        return self.release(out, order=None, channel=message.channel, allowances=allowances)

    def _role_prompt(self, message: InboundMessage) -> list[GateResult]:
        assert self.menu is not None
        owner = self.is_owner(message.sender_id)
        text, allowances = self.menu.role_prompt(owner=owner)
        buttons = [("Buyer", "buyer"), ("Seller", "seller")]
        if owner:
            buttons.append(("Owner", "owner"))
        return self._menu_reply(message, text, allowances, buttons=buttons)

    def _menu_buyer(self, message: InboundMessage) -> list[GateResult]:
        """Register the sender as a guest shop (if new), then the welcome and the storefronts."""
        assert self.menu is not None and self.guests is not None
        shopper = self.guests.guest_for(message.sender_id)
        if shopper is None:
            sender = hash_id(message.sender_id)
            try:
                shopper = self.guests.join(message.sender_id, language=Language.ENGLISH)
            except GuestsFull:
                self.audit("guest_full", {"sender": sender})
                return self.notify("guest_full", message, Language.ENGLISH)
            except MasterDataError:
                return self.reason_notice(ReasonCode.UNKNOWN_SENDER, message, Language.ENGLISH)
            self.audit("guest_joined", {"sender": sender, "customer_id": shopper.customer_id})
        self.menu.set_mode(message.sender_id, SHOPS)
        results = self._guest_welcome(message, shopper, shopper.preferred_language)
        return results + self._menu_reply(message, *self.menu.shops_text())

    def _shop_list(
        self, message: InboundMessage, number: int, customer: Customer | None
    ) -> list[GateResult]:
        assert self.menu is not None
        shopper = customer or self.world.customer_by_wa_id(message.sender_id)
        if shopper is None:
            return self._menu_buyer(message)
        front = STOREFRONTS[number - 1]
        items = shop_items(front, self.world, self.engine, shopper)
        return self._menu_reply(message, *self.menu.shop_text(front, items))

    def _order_label(self, order: Order) -> str:
        shop = self.world.customer(order.customer_id).shop_name
        front = self.menu.shop_of(order.order_id) if self.menu is not None else None
        return f"{shop} from {front}" if front else shop

    def _seller_enter(self, message: InboundMessage) -> list[GateResult]:
        """A seller who is in: the dashboard, or the shop question when no shop is chosen yet."""
        assert self.menu is not None
        if self.menu.seller_shop(message.sender_id) is None:
            return self._seller_ask_shop(message)
        self.menu.set_mode(message.sender_id, SELLER)
        return self._seller_dashboard(message)

    def _seller_ask_shop(self, message: InboundMessage) -> list[GateResult]:
        assert self.menu is not None
        self.menu.set_mode(message.sender_id, SELLER_SHOP)
        return self._menu_reply(message, *self.menu.seller_shop_text())

    def _seller_dashboard(self, message: InboundMessage) -> list[GateResult]:
        """What waits for a demo seller: guest orders of the shop they run, newest cards with
        buttons."""
        assert self.menu is not None
        shop_key = self.menu.seller_shop(message.sender_id) or ""
        queue = [
            o
            for status in (OrderStatus.AWAITING_OWNER_APPROVAL, OrderStatus.HELD)
            for o in self.store.list_orders(status, limit=None)
            if self.is_guest_order(o)
        ]
        queue = filter_orders_by_storefront(queue, shop_key, self.world, self.store)
        queue.sort(key=lambda o: o.updated_at, reverse=True)
        rows = [
            (o.order_id, self._order_label(o), o.subtotal_paise, o.status is OrderStatus.HELD)
            for o in queue[:OWNER_LIST_MAX]
        ]
        results = self._menu_reply(
            message,
            *self.menu.seller_summary(rows, shop_key),
            buttons=[("Change shop", "shop")],
        )
        for order in queue[:OWNER_CARDS_MAX]:
            results += self._seller_card(order, message.sender_id)
        return results

    def _seller_card(self, order: Order, to: str) -> list[GateResult]:
        """A guest order's approval card for a demo seller, through the customer gate."""
        replies = mod("replies")
        customer = self.world.customer(order.customer_id)
        ledger = self.ledger(customer)
        decision = self.stored_decision(order)
        card = replies.render_owner_card(
            decision,
            catalogue=self.world.catalogue,
            to=to,
            customer=customer,
            ledger=ledger,
            button_signer=self.signer(None),
        )
        allowances = replies.Allowances.for_owner_card(decision, customer=customer, ledger=ledger)
        return self.release(card, order=order, channel="whatsapp", allowances=allowances)

    def _seller_tap(self, message: InboundMessage) -> list[GateResult]:
        """A demo seller's Approve / Reject tap on a guest order, then a one-line result."""
        tap = verify_button(message.button_payload, self.secret)
        results = self.buttons.handle(message, None)
        if tap is not None:
            order = self.store.get_order(tap.order_id)
            if order is not None and self.is_guest_order(order):
                state = order.status.value.replace("_", " ")
                text = (
                    f"Order {order.order_id} is now {state}. The buyer hears back on WhatsApp. "
                    "Send EXIT for the menu."
                )
                out = OutboundMessage(
                    to=message.sender_id, text=text, language=Language.ENGLISH, kind="menu"
                )
                results += self.release(
                    out,
                    order=None,
                    channel=message.channel,
                    allowances=mod("replies").Allowances(phrases=(order.order_id,)),
                )
        return results

    # ------------------------------------------------------------------ guest demo

    def _guest_join(self, message: InboundMessage) -> list[GateResult] | None:
        """Register a stranger who sent the join word and send the welcome. ``None`` when the
        number cannot be a guest (it belongs to a registered or unknown-tier shop)."""
        assert self.guests is not None
        language = self.language_of(message)
        sender = hash_id(message.sender_id)
        try:
            customer = self.guests.join(message.sender_id, language=language)
        except GuestsFull:
            self.audit("guest_full", {"sender": sender})
            return self.notify("guest_full", message, language)
        except MasterDataError:
            return None
        self.audit("guest_joined", {"sender": sender, "customer_id": customer.customer_id})
        return self._guest_welcome(message, customer, language)

    def _guest_welcome(
        self, message: InboundMessage, customer: Customer, language: Language
    ) -> list[GateResult]:
        booked = self.store.list_orders(
            None,
            1,
            customer_id=customer.customer_id,
            statuses=[OrderStatus.APPROVED, OrderStatus.DISPATCHED, OrderStatus.DELIVERED],
        )
        text, allowances = welcome(customer, self.settings, language, has_booked=bool(booked))
        out = OutboundMessage(to=message.sender_id, text=text, language=language, kind="info")
        return self.release(out, order=None, channel=message.channel, allowances=allowances)

    def _guest_turn(self, message: InboundMessage, customer: Customer) -> list[GateResult] | None:
        """STOP, the join word again, and the hourly limit for a guest shop. ``None`` lets the
        message through to the normal flow."""
        assert self.guests is not None
        if message.kind is InputKind.BUTTON:
            return None
        language = customer.preferred_language
        if message.kind is InputKind.TEXT and self.guests.is_stop(message.text):
            self.guests.leave(message.sender_id)
            if self.menu is not None:
                self.menu.forget(message.sender_id)
            self.audit(
                "guest_left",
                {"sender": hash_id(message.sender_id), "customer_id": customer.customer_id},
            )
            return self.notify("guest_left", message, language)
        if message.kind is InputKind.TEXT and self.guests.is_join(message.text):
            return self._guest_welcome(message, customer, language)
        if not self.guests.allow(message.sender_id):
            self.audit(
                "guest_rate_limited",
                {"sender": hash_id(message.sender_id), "customer_id": customer.customer_id},
            )
            if self.guests.first_refusal(message.sender_id):
                return self.notify("guest_rate_limited", message, language)
            return []
        return None

    # ------------------------------------------------------------------ order flow

    def _order_flow(
        self, message: InboundMessage, media_bytes: bytes | None, customer: Customer
    ) -> list[GateResult]:
        results: list[GateResult] = []
        if message.kind is InputKind.TEXT and is_status_question(message.text):
            return self._order_status(message, customer)
        ack = notices.ack_for(message.kind)
        if ack:
            results += self.notify(ack, message, customer.preferred_language)
        summary = mod("intake").to_text(
            message, media_bytes, self.providers, keyterms=self.keyterms
        )
        primary = self.extract(summary.text, summary.language)
        reasons = [*summary.reason_codes, *primary.reason_codes]
        disputed: set[int] = set()
        alt_text = next((t for t in summary.alt_texts.values() if t != summary.text), None)
        if summary.kind is InputKind.VOICE and alt_text:
            alt = self.extract(alt_text, summary.language)
            reasons += self.compare_readings(primary, alt)
            disputed = disputed_lines(primary, alt)
        if message.forwarded:
            reasons.append(ReasonCode.FORWARDED_MESSAGE)
        self.audit(
            "extraction",
            {
                "message_id": message.message_id,
                "intent": primary.intent,
                "lines": len(primary.lines),
                "language": summary.language,
                "text": summary.text,
                "reason_codes": dedupe(reasons),
            },
        )

        product_lines = [
            (i, d)
            for i, d in enumerate(primary.lines)
            if d.product_text.strip() and not is_own_letterhead(d, customer)
        ]
        language = summary.language
        repeat = mod("parsing.rule_extract").REPEAT_NOTE in primary.notes
        if repeat and not product_lines and primary.intent in (Intent.ORDER, Intent.CHANGE):
            return results + self._repeat_last(message, customer, language, reasons)
        if primary.intent is Intent.PRICE_ASK and not product_lines:
            return results + self.negotiation.follow_up(message, customer, primary, language)
        if primary.intent not in (Intent.ORDER, Intent.PRICE_ASK) or not product_lines:
            return results + self._non_order(
                message, customer, primary.intent, language, summary.text
            )

        order = self._new_order(message, customer, language, product_lines, reasons, disputed)
        record_readings(self.store, order, summary.alt_texts)  # whole-message disagreement only
        order = self._match(order, customer)
        earlier = self._duplicate_of(order, message, media_bytes)
        if earlier:
            codes = dedupe([*order.reason_codes, ReasonCode.POSSIBLE_DUPLICATE_ORDER])
            order = order.model_copy(update={"reason_codes": codes})
            self.audit("possible_duplicate", {"earlier_order": earlier}, order_id=order.order_id)

        decision = self.decide(order, customer)
        order, new_asks = self.negotiation.evaluate(decision.order, customer)
        decision = decision.model_copy(update={"order": order})
        self.save_decision(decision)
        results += self.negotiation.announce(order, new_asks, customer)
        return results + self.reply(decision, customer)

    def _order_status(self, message: InboundMessage, customer: Customer) -> list[GateResult]:
        """Answer "mera order kahan hai" from the shop's latest order in an answered status."""
        latest = self.store.list_orders(
            None, 1, customer_id=customer.customer_id, statuses=list(ANSWERED)
        )
        order = latest[0] if latest else None
        try:
            detected = mod("intake").language_of(message.text or "")
            language = reply_language(message.text, detected)
        except (ImportError, AttributeError):
            language = customer.preferred_language
        self.audit(
            "order_status_asked",
            {"status": order.status if order else None},
            order_id=order.order_id if order else None,
        )
        out = OutboundMessage(
            to=message.sender_id,
            text=status_text(order, language),
            language=language,
            kind="info",
            order_id=order.order_id if order else None,
        )
        return self.release(out, order=order, channel=message.channel)

    def _repeat_last(
        self,
        message: InboundMessage,
        customer: Customer,
        language: Language,
        reasons: list[ReasonCode],
    ) -> list[GateResult]:
        """ "Pichhla order dobara bhej do": a new draft with the lines of the shop's last booked
        order, re-priced today by the price engine and checked again for stock and credit,
        then read back for the shop to confirm like any order."""
        booked = self.store.list_orders(
            None,
            1,
            customer_id=customer.customer_id,
            statuses=[OrderStatus.APPROVED, OrderStatus.DISPATCHED, OrderStatus.DELIVERED],
        )
        if not booked:
            self.audit("repeat_without_history", {"customer_id": customer.customer_id})
            return self.notify("repeat_none", message, language)
        last = booked[0]
        lines = [
            OrderLine(
                line_no=n,
                draft=line.draft,
                match=line.match,
                sku_id=line.sku_id,
                unit=line.unit,
                qty_in_unit=line.qty_in_unit,
            )
            for n, line in enumerate((x for x in last.lines if x.sku_id and x.filled_pieces), 1)
        ]
        if not lines:
            return self.notify("repeat_none", message, language)
        now = self.now()
        order = Order(
            order_id=new_order_id(),
            customer_id=customer.customer_id,
            channel=message.channel,
            source_message_ids=[message.message_id],
            input_kind=message.kind,
            language=language,
            lines=lines,
            reason_codes=dedupe(reasons),
            created_at=now,
            updated_at=now,
        )
        self.audit("repeat_order", {"repeat_of": last.order_id}, order_id=order.order_id)
        decision = self.decide(order, customer)
        self.save_decision(decision)
        return self.reply(decision, customer)

    def extract(self, text: str, language: Language) -> ExtractionResult:
        """``extraction.extract``; until that module ships, the deterministic baseline
        ``parsing.rule_extract`` (which ``extract`` itself always runs first)."""
        extract = getattr(mod("extraction"), "extract", None)
        if extract is not None:
            try:
                settings = self.settings
                return extract(
                    text,
                    llm=self.providers.extractor_llm,
                    language=language,
                    classifier=self.providers.intent_classifier,
                    route_threshold=(
                        settings.intent_router_threshold if settings.intent_router else None
                    ),
                )
            except NotImplementedError:
                pass
        log.info("extraction.extract unavailable; using parsing.rule_extract")
        return mod("parsing").rule_extract(text)

    def compare_readings(
        self, primary: ExtractionResult, alt: ExtractionResult
    ) -> list[ReasonCode]:
        """``extraction.compare_readings``, or (until it ships) disagreement on any line."""
        compare = getattr(mod("extraction"), "compare_readings", None)
        if compare is not None:
            try:
                return list(compare(primary, alt))
            except NotImplementedError:
                pass
        same_count = len(primary.lines) == len(alt.lines)
        if same_count and not disputed_lines(primary, alt):
            return []
        return [ReasonCode.ASR_DISAGREEMENT]

    def _new_order(
        self,
        message: InboundMessage,
        customer: Customer,
        language: Language,
        product_lines: list[tuple[int, Any]],
        reasons: list[ReasonCode],
        disputed: set[int],
    ) -> Order:
        """Build the RECEIVED order. Speech disagreement is pinned to the disputed lines when the
        two readings found the same lines, so the shop confirms one line instead of retyping."""
        order_codes = dedupe(reasons)
        if disputed and ReasonCode.ASR_DISAGREEMENT in order_codes:
            order_codes.remove(ReasonCode.ASR_DISAGREEMENT)
        lines = []
        for n, (index, draft) in enumerate(product_lines, start=1):
            codes = [ReasonCode.ASR_DISAGREEMENT] if index in disputed else []
            lines.append(
                OrderLine(
                    line_no=n,
                    draft=draft,
                    unit=draft.unit,
                    qty_in_unit=draft.quantity,
                    reason_codes=codes,
                )
            )
        now = self.now()
        return Order(
            order_id=new_order_id(),
            customer_id=customer.customer_id,
            channel=message.channel,
            source_message_ids=[message.message_id],
            input_kind=message.kind,
            language=language,
            lines=lines,
            reason_codes=order_codes,
            created_at=now,
            updated_at=now,
        )

    def _match(self, order: Order, customer: Customer) -> Order:
        history = self.world.history(customer.customer_id)
        lines = []
        for line in order.lines:
            result = self.matcher.match(line.draft, customer, history)
            lines.append(
                line.model_copy(
                    update={
                        "match": result,
                        "sku_id": result.sku_id,
                        "reason_codes": dedupe([*line.reason_codes, *result.reason_codes]),
                    }
                )
            )
        return order.model_copy(update={"lines": lines})

    def _duplicate_of(
        self, order: Order, message: InboundMessage, media_bytes: bytes | None
    ) -> str | None:
        orders = mod("orders")
        drafts = [line.draft for line in order.lines]
        fingerprint = orders.content_fingerprint(order.customer_id, drafts)
        earlier = self.store.record_fingerprint(order.customer_id, fingerprint, order.order_id)
        if message.kind is InputKind.IMAGE and media_bytes:
            try:
                image_fp = orders.image_fingerprint(media_bytes)
            except ValueError:
                return earlier
            earlier = earlier or self.store.record_fingerprint(
                order.customer_id, image_fp, order.order_id
            )
        return earlier

    def ledger(self, customer: Customer) -> LedgerSummary:
        """The shop's credit position on the world's business date."""
        invoices = self.store.list_invoices(customer_id=customer.customer_id, status="open")
        return mod("rules").ledger_summary(customer, invoices, self.world.today)

    def mov_paise(self, customer: Customer) -> int | None:
        """The shop's minimum order value."""
        return self.world.price_book.policy.mov_paise_by_tier.get(customer.tier)

    def decide(self, order: Order, customer: Customer) -> Decision:
        """Run the rules engine and move the order to the status its action implies.

        Decide-and-reserve runs under one lock, so two shops racing for the last cartons get one
        full fill and one part-fill instead of two promises. What the audit log records for the
        order (the owner's credit override, a disputed voice note's readings) is passed in too.
        """
        rules = mod("rules")
        catalogue = self.world.catalogue
        order = rules.resolve_quantities(order, catalogue)
        ledger = self.ledger(customer)
        facts = decision_facts(self.store, order)
        with self._stock_lock:
            if order.status is not OrderStatus.RECEIVED:
                self.release_stock(order)  # re-deciding: its own earlier reservation is free again
            context = rules.DecisionContext(
                customer=customer,
                ledger=ledger,
                stock=self.store.stock_snapshot(),
                history=self.world.history(customer.customer_id),
                today=self.world.today,
                **facts,
            )
            decision = rules.decide(
                order, context, self.engine, catalogue, policy=self.rules_policy
            )
            target = mod("orders").status_for_action(decision.action)
            moved = self.move(decision.order, target)
            if moved.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION:
                self.reserve_stock(moved)
        return decision.model_copy(update={"order": moved})

    def save_decision(self, decision: Decision) -> None:
        """Persist the order and audit the decision (clarifications kept for button answers)."""
        self.save(
            decision.order,
            "decision",
            {
                "action": decision.action,
                "reason_codes": decision.reason_codes,
                "explanation": decision.explanation,
                "clarifications": [c.model_dump(mode="json") for c in decision.clarifications],
            },
        )

    def reply(self, decision: Decision, customer: Customer) -> list[GateResult]:
        """Render the decision for the shop and, on a hold, send the owner a card."""
        replies = mod("replies")
        order = decision.order
        ledger = self.ledger(customer)
        mov = self.mov_paise(customer)
        messages = replies.render(
            decision,
            language=order.language,
            catalogue=self.world.catalogue,
            to=customer.wa_id,
            ledger=ledger,
            mov_paise=mov,
            button_signer=self.signer(),
        )
        allowances = replies.Allowances.for_decision(decision, ledger=ledger, mov_paise=mov)
        results: list[GateResult] = []
        for message in messages:
            results += self.release(
                message, order=order, channel=order.channel, allowances=allowances
            )
        if decision.action is OrderAction.HOLD:
            results += self.owner_card(decision)
        return results

    def confirm_approved(self, order: Order, customer: Customer) -> list[GateResult]:
        """The final "order pakka" message after the owner approves."""
        message = mod("replies").render_confirmation(
            order, language=order.language, catalogue=self.world.catalogue, to=customer.wa_id
        )
        base = self.settings.public_base_url.rstrip("/")
        if base and self.guests is not None and self.guests.is_guest(customer):
            links = order_links(base, order.order_id)
            message = message.model_copy(update={"text": f"{message.text}\n\n{links}"})
        invoice = self._invoice_of(order, customer)
        upi = mod("app.upi")
        pay_link = upi.upi_link(self.settings, invoice) if invoice is not None else None
        allowances = None
        if pay_link is not None and invoice is not None:
            # The link's amount is the stored invoice balance; register it like any figure.
            line = f"Pay by UPI: {pay_link}"
            message = message.model_copy(update={"text": f"{message.text}\n\n{line}"})
            allowances = mod("replies").Allowances(
                amounts_paise=frozenset({invoice.outstanding_paise}), phrases=(pay_link,)
            )
        if self.settings.invoice_pdf_replies and order.channel == "whatsapp":
            message = self._with_invoice(message, order, customer, invoice, pay_link)
        return self.release(message, order=order, channel=order.channel, allowances=allowances)

    def _invoice_of(self, order: Order, customer: Customer) -> Any:
        """The stored invoice the approval issued for ``order`` (``None`` if there is none)."""
        return next(
            (
                i
                for i in self.store.list_invoices(customer_id=customer.customer_id)
                if i.order_id == order.order_id
            ),
            None,
        )

    def _with_invoice(
        self,
        message: OutboundMessage,
        order: Order,
        customer: Customer,
        invoice: Any,
        pay_link: str | None = None,
    ) -> Any:
        """Attach the stored invoice as a PDF (Meta WhatsApp), or on Twilio add a line linking
        to the order page. The PDF is built only from the stored invoice record; the message
        still passes the gate as usual, and is not sent at all if the gate holds it."""
        live = self.outbox is not None and self.outbox.whatsapp_enabled
        base = self.settings.public_base_url.rstrip("/")
        if self.settings.whatsapp_provider == "twilio":
            if not base or GuestDesk.is_guest(customer):  # a guest already has the links
                return message
            line = f"Invoice: {base}/console/orders/{order.order_id}"
            return message.model_copy(update={"text": f"{message.text}\n\n{line}"})
        if not live or invoice is None:
            return message
        try:
            qr = mod("app.upi").qr_png(pay_link) if pay_link else None
            pdf = mod("exports.invoice_pdf").invoice_pdf(
                invoice,
                distributor=self.world.distributor_name,
                shop=customer,
                payment_qr_png=qr,
                payment_note=f"Scan with any UPI app to pay {invoice.invoice_id}." if qr else None,
            )
            folder = Path(self.settings.media_dir) / "invoices"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{invoice.invoice_id}-{uuid.uuid4().hex[:8]}.pdf"
            path.write_bytes(pdf)
        except Exception as exc:
            log.warning("invoice PDF skipped for %s: %s", order.order_id, exc)
            self.audit(
                "invoice_pdf_failed",
                {"error": f"{type(exc).__name__}: {exc}"},
                order_id=order.order_id,
            )
            return message
        return message.model_copy(
            update={"document_path": str(path), "document_name": f"{invoice.invoice_id}.pdf"}
        )

    def dispatch(self, order_id: str, *, expected_version: int | None = None) -> Order:
        """Commit dispatch and report the stored state through the shop's outbound gate."""
        with self.order_lock(order_id):
            order = self.store.dispatch_order(order_id, expected_version=expected_version)
            self._notify_fulfilment(order)
            return order

    def deliver(self, order_id: str, *, expected_version: int | None = None) -> Order:
        """Commit delivery and report the stored state through the shop's outbound gate."""
        with self.order_lock(order_id):
            order = self.store.deliver_order(order_id, expected_version=expected_version)
            self._notify_fulfilment(order)
            return order

    def _notify_fulfilment(self, order: Order) -> None:
        customer = self.world.customer(order.customer_id)
        message = mod("replies").render_fulfilment(order, to=customer.wa_id)
        self.release(message, order=order, channel=order.channel)

    def owner_card(
        self,
        decision: Decision,
        remap: dict[str, str] | None = None,
        *,
        channel: str | None = None,
    ) -> list[GateResult]:
        """Send the owner an approval card (Approve / Reject / Edit) through the owner gate, on
        the order's channel or on ``channel`` when the owner asked for it there."""
        replies = mod("replies")
        order = decision.order
        customer = self.world.customer(order.customer_id)
        guest = self.guests is not None and self.guests.is_guest(customer)
        if guest and customer.sender_tier is not SenderTier.KNOWN:
            return []  # the guest left the demo; the real owner never gets guest cards
        if guest:
            # A guest's order waits for a seller: in the seller console, and on WhatsApp for
            # anyone logged in as a demo seller. The guest is told where, through the customer
            # gate. The real owner never gets a guest card.
            front = self.menu.note_order(customer.wa_id, order.order_id) if self.menu else None
            if front is not None:
                self.store.set_order_storefront(order.order_id, front.key)
            text, allowances = seller_wait(
                order.order_id, self.settings, order.language, front.name if front else None
            )
            notice = OutboundMessage(
                to=customer.wa_id, text=text, language=order.language, kind="seller_wait"
            )
            results = self.release(
                notice, order=order, channel=order.channel, allowances=allowances
            )
            if self.menu_on and self.menu is not None and order.channel == "whatsapp":
                recorded = self.store.order_storefront(order.order_id)
                belongs = storefronts_of(order, self.world, recorded)
                for seller in self.menu.sellers(belongs):
                    results += self._seller_card(order, seller)
            return results
        ledger = self.ledger(customer)
        card = replies.render_owner_card(
            decision,
            catalogue=self.world.catalogue,
            to=self.owner_id,
            customer=customer,
            ledger=ledger,
            button_signer=self.signer(remap),
        )
        allowances = replies.Allowances.for_owner_card(decision, customer=customer, ledger=ledger)
        return self.release(
            card,
            order=order,
            channel=self.owner_channel(channel or order.channel),
            allowances=allowances,
            owner=True,
        )

    def _non_order(
        self,
        message: InboundMessage,
        customer: Customer,
        intent: Intent,
        language: Language,
        text: str,
    ) -> list[GateResult]:
        if intent is not Intent.PAYMENT_CLAIM:
            return self.notify(_NOTICE_FOR_INTENT.get(intent, "enquiry"), message, language)
        if not self.store.record_payment_claim(
            customer.customer_id,
            message.message_id,
            text,
            message.received_at,
        ):
            return []
        results = self.reason_notice(ReasonCode.PAYMENT_CLAIM_UNVERIFIED, message, language)
        return results + self.owner_note(
            f"{customer.shop_name} says a payment was made. It is unverified: match the UTR "
            "with the bank statement before recording it.",
            order_id=None,
            channel=message.channel,
        )

    def _owner_text(self, message: InboundMessage) -> list[GateResult]:
        text = " ".join((message.text or "").lower().split())
        if text in _KILL_ON or text in _KILL_OFF:
            self.set_kill_switch(text in _KILL_ON, actor="owner-chat")
            state = "ON: nothing will be sent to customers" if self.kill_switch else "OFF"
            reply = f"Kill switch {state}."
        else:
            return self._owner_summary(message.channel)
        return self.owner_note(reply, order_id=None, channel=message.channel)

    def _owner_summary(self, channel: str) -> list[GateResult]:
        """What waits for the owner, by name, then the newest approval cards to tap in chat."""
        waiting = self.store.list_orders(OrderStatus.AWAITING_OWNER_APPROVAL, limit=None)
        held = self.store.list_orders(OrderStatus.HELD, limit=None)
        waiting = [o for o in waiting if not self.is_guest_order(o)]
        held = [o for o in held if not self.is_guest_order(o)]
        queue = waiting + held
        if not queue:
            lines = ["Nothing waits for you right now. New orders will come here to approve."]
        else:
            lines = [
                f"{len(waiting)} order(s) await your approval and {len(held)} are on credit hold."
            ]
            for order in queue[:OWNER_LIST_MAX]:
                shop = self.world.customer(order.customer_id).shop_name
                state = "on hold" if order.status is OrderStatus.HELD else "to approve"
                lines.append(
                    f"• {order.order_id}: {shop}, {format_inr(order.subtotal_paise)} ({state})"
                )
            if len(queue) > OWNER_LIST_MAX:
                lines.append(f"…and {len(queue) - OWNER_LIST_MAX} more.")
            shown = min(len(queue), OWNER_CARDS_MAX)
            lines.append(f"The {shown} newest are below with Approve and Reject buttons.")
        base = self.settings.public_base_url.rstrip("/")
        lines.append(f"All orders: {base}/console/queue" if base else "All orders: /owner")
        lines.append("Send 'BOT BAND' to stop all customer messages.")
        results = self.owner_note("\n".join(lines), order_id=None, channel=channel)
        for order in queue[:OWNER_CARDS_MAX]:
            results += self.owner_card(self.stored_decision(order), channel=channel)
        return results

    # ------------------------------------------------------------------ state helpers

    def move(self, order: Order, target: OrderStatus, reason: ReasonCode | None = None) -> Order:
        """Transition ``order`` through the state machine (version + 1). A same-status move that
        the machine does not list is a content change: the version is bumped all the same."""
        orders = mod("orders")
        if order.status is target and not orders.can_transition(target, target):
            return bump_version(order, self.now())
        return orders.transition(order, target, reason=reason, at=self.now())

    def save(self, order: Order, event: str, payload: dict[str, Any] | None = None) -> None:
        """Persist ``order`` and append an audit event for it."""
        self.store.save_order(order)
        self.audit(
            event,
            {"status": order.status, "version": order.version, **(payload or {})},
            order_id=order.order_id,
        )

    def audit(self, event: str, payload: dict[str, Any], *, order_id: str | None = None) -> None:
        """Append to the hash-chained audit log."""
        self.store.append_audit(event, payload, order_id=order_id)

    def last_decision(self, order_id: str) -> dict[str, Any]:
        """Payload of the latest ``decision`` audit event for ``order_id`` (empty if none)."""
        for entry in reversed(self.store.audit_log(order_id)):
            if entry_event(entry) == "decision":
                return entry_payload(entry)
        return {}

    def stored_decision(self, order: Order) -> Decision:
        """A Decision for a stored order, with the explanation and questions of its last
        ``decision`` event (used for owner cards and re-sent read-backs)."""
        last = self.last_decision(order.order_id)
        return decision_from(
            order,
            explanation=last.get("explanation", []),
            clarifications=[Clarification(**c) for c in last.get("clarifications", [])]
            if order.status is OrderStatus.NEEDS_CLARIFICATION
            else [],
        )

    def reserve_stock(self, order: Order) -> None:
        """Reserve stock for ``order`` (the store makes this idempotent per order)."""
        filled = self.store.reserve_stock(order)
        self.audit("stock_reserved", {"filled": filled}, order_id=order.order_id)

    def release_stock(self, order: Order) -> None:
        """Release whatever the order holds (safe if it holds nothing)."""
        self.store.release_stock(order)
        self.audit("stock_released", {}, order_id=order.order_id)

    def set_kill_switch(self, on: bool, *, actor: str) -> None:
        """Turn the kill switch on or off (audited; restored on restart)."""
        with self._kill_lock:
            self._kill_touched = True
            self.kill_switch = on
            self.audit("kill_switch", {"on": on, "actor": actor})

    def verified_offers(self, order: Order | None) -> list[Offer]:
        """Counter offers on ``order`` whose signatures verify and that have not expired."""
        if order is None:
            return []
        offers = [n.counter_offer for n in order.negotiations if n.counter_offer is not None]
        return [o for o in offers if self.engine.verify_offer(o)]

    def language_of(self, message: InboundMessage) -> Language:
        """Best guess of the sender's language, for notices sent before extraction."""
        customer = self.world.customer_by_wa_id(message.sender_id)
        if customer is not None:
            return customer.preferred_language
        try:
            return mod("intake").language_of(message.text or "")
        except (ImportError, AttributeError):
            return Language.HINGLISH

    # ------------------------------------------------------------------ outbound

    def notify(
        self, name: str, message: InboundMessage, language: Language, order: Order | None = None
    ) -> list[GateResult]:
        """Send the app's fixed notice ``name`` back to the sender of ``message``."""
        out = notices.notice(
            name,
            to=message.sender_id,
            language=language,
            order_id=order.order_id if order else None,
        )
        return self.release(out, order=order, channel=message.channel)

    def reason_notice(
        self,
        reason: ReasonCode,
        message: InboundMessage,
        language: Language,
        order: Order | None = None,
    ) -> list[GateResult]:
        """Send the ``replies`` notice for a safety reason code (unknown sender, stale tap...)."""
        rendered = mod("replies").render_notice(
            reason,
            language=language,
            to=message.sender_id,
            order_id=order.order_id if order else None,
        )
        results: list[GateResult] = []
        for out in rendered:
            results += self.release(out, order=order, channel=message.channel)
        return results

    def release(
        self,
        message: OutboundMessage,
        *,
        order: Order | None,
        channel: str,
        allowances: Any = None,
        owner: bool = False,
    ) -> list[GateResult]:
        """Gate, audit and (if released) send one rendered message.

        A held customer message is never sent. Unless the kill switch caused it, the shop gets a
        neutral "team will reply" notice instead and the owner is told why.
        """
        message = self.sign_buttons(message, order)
        result: GateResult = self.gate(owner=owner).release(
            message,
            order=order,
            offers=self.verified_offers(order),
            allowances=allowances,
        )
        if result.released and not owner:
            result = self._with_voice(result, channel)
        self._after_gate(result, order, channel, owner=owner)
        if result.released or (self.kill_switch and not owner):
            return [result]
        results = [result]
        if not owner:
            fallback = notices.notice(
                "fallback", to=message.to, language=message.language, order_id=message.order_id
            )
            second: GateResult = self.gate().release(fallback, order=order, offers=[])
            self._after_gate(second, order, channel)
            results.append(second)
        codes = ", ".join(code.value for code in result.reason_codes) or "held"
        order_id = order.order_id if order else message.order_id
        results += self.owner_note(
            f"A {message.kind} message{f' for {order_id}' if order_id else ''} was held by the "
            f"outbound gate ({codes}). Review it on /owner.",
            order_id=order_id,
            channel=channel,
        )
        return results

    def _with_voice(self, result: GateResult, channel: str) -> GateResult:
        """With ``VOICE_REPLIES``, answer a voice note with a voice note as well: the text that
        just passed the gate (and only that text) is spoken and attached. Meta WhatsApp only;
        any failure leaves the text reply as it is."""
        message = result.message
        live = self.outbox is not None and self.outbox.whatsapp_enabled
        if (
            not self.settings.voice_replies
            or not self._voice_turn_var.get()
            or channel != "whatsapp"
            or not live
            or self.settings.whatsapp_provider != "meta"
            or message.kind not in _SPOKEN_KINDS
            or self.providers.tts is None
        ):
            return result
        try:
            audio = self.providers.tts.synthesize(message.text, language=message.language)
            folder = Path(self.settings.media_dir) / "voice-replies"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{uuid.uuid4().hex}.ogg"
            path.write_bytes(audio)
        except Exception as exc:
            log.warning("voice reply skipped: %s", exc)
            self.audit("voice_reply_failed", {"error": f"{type(exc).__name__}: {exc}"})
            return result
        spoken = message.model_copy(update={"audio_path": str(path)})
        return result.model_copy(update={"message": spoken})

    def record_gated(self, result: GateResult, *, channel: str) -> None:
        """Audit a gate result the caller produced itself and send it if released. For
        messages that start no conversation (payment reminders): no fallback notice, no note."""
        self._after_gate(result, None, channel)

    def owner_note(self, text: str, *, order_id: str | None, channel: str) -> list[GateResult]:
        """Send the owner a short internal English note (no gate, no kill switch). Notes about a
        guest demo order go to the web chat log only, never to the owner's WhatsApp."""
        note = notices.owner_note(text, to=self.owner_id, order_id=order_id)
        result = GateResult(released=True, message=note)
        if self._guest_turn_var.get():
            channel = "webchat"
        elif order_id is not None:
            order = self.store.get_order(order_id)
            if order is not None and self.is_guest_order(order):
                channel = "webchat"
        self._after_gate(result, None, self.owner_channel(channel), owner=True)
        return [result]

    def sign_buttons(self, message: OutboundMessage, order: Order | None) -> OutboundMessage:
        """Make sure every button id is a signed ``o:order:version:action:nonce:mac`` payload.

        ``replies`` signs through :meth:`signer`; anything still unsigned (an ``unsigned:...``
        placeholder or a bare action such as ``accept``) is signed here. Buttons on a message
        without an order are dropped: they could never be honoured.
        """
        if not message.buttons:
            return message
        if order is None and message.kind == "menu":
            # Demo menu choices ("demo:buyer") carry no order and no authority: keep them.
            menu_buttons = [b for b in message.buttons if b.id.startswith(BUTTON_PREFIX)]
            return message.model_copy(update={"buttons": menu_buttons})
        if order is None:
            log.warning("dropping buttons on a %s message without an order", message.kind)
            return message.model_copy(update={"buttons": []})
        signed: list[Button] = []
        for i, button in enumerate(message.buttons):
            if verify_button(button.id, self.secret) is not None:
                signed.append(button)
                continue
            raw = button.id.rsplit(":", 1)[-1] if button.id.startswith("unsigned:") else button.id
            action = canonical(action_name(raw, i))
            payload = sign_button(order.order_id, order.version, action, self.secret)
            signed.append(Button(id=payload, title=button.title))
        return message.model_copy(
            update={"buttons": signed, "order_id": order.order_id, "order_version": order.version}
        )

    def _after_gate(
        self, result: GateResult, order: Order | None, channel: str, *, owner: bool = False
    ) -> None:
        message = result.message
        order_id = order.order_id if order else message.order_id
        self.audit(
            "outbound",
            {
                "to": hash_id(message.to),
                "kind": message.kind,
                "owner": owner,
                "released": result.released,
                "reason_codes": result.reason_codes,
                "violations": [v.model_dump(mode="json") for v in result.violations],
                "text": message.text,
            },
            order_id=order_id,
        )
        if result.released:
            self._deliver(message, channel, order_id, owner=owner)

    def _deliver(
        self, message: OutboundMessage, channel: str, order_id: str | None, *, owner: bool
    ) -> None:
        if self.outbox is None:
            return
        try:
            self.outbox.send(message, channel, now=self.now(), owner=owner)
        except Exception as exc:
            log.warning("delivery to %s failed: %s", channel, exc)
            self.audit(
                "delivery_failed",
                {
                    "to": hash_id(message.to),
                    "channel": channel,
                    "error": str(exc),
                    "code": getattr(exc, "code", None),
                },
                order_id=order_id,
            )


def is_own_letterhead(draft: OrderLineDraft, customer: Customer) -> bool:
    """A chit's header that is just the sender's own shop name ("Jain Super Store").

    Only a line with no quantity counts, so an order line is never dropped by this check.
    """
    if draft.quantity is not None:
        return False
    text, shop = normalize(draft.product_text), normalize(customer.shop_name)
    return bool(text) and fuzz.ratio(text, shop) >= 90


def disputed_lines(primary: ExtractionResult, alt: ExtractionResult) -> set[int]:
    """Indexes of lines whose quantity or unit differ between two readings of one voice note.

    Empty when the readings found a different number of lines (the whole message is disputed).
    """
    if len(primary.lines) != len(alt.lines):
        return set()
    return {
        i
        for i, (a, b) in enumerate(zip(primary.lines, alt.lines, strict=True))
        if (a.quantity, a.unit) != (b.quantity, b.unit)
    }


def inbound_payload(message: InboundMessage) -> dict[str, Any]:
    """Audit payload for an inbound message (sender hashed, text kept for the owner)."""
    return {
        "message_id": message.message_id,
        "channel": message.channel,
        "sender": hash_id(message.sender_id),
        "kind": message.kind,
        "text": message.text,
        "forwarded": message.forwarded,
        "media": message.media.mime_type if message.media else None,
    }


def entry_event(entry: dict[str, Any]) -> str:
    """The event name of an audit entry returned by ``Store.audit_log``."""
    return str(entry.get("event") or "")


def entry_payload(entry: dict[str, Any]) -> dict[str, Any]:
    """The payload of an audit entry returned by ``Store.audit_log``."""
    payload = entry.get("payload")
    return payload if isinstance(payload, dict) else {}


__all__ = [
    "Pipeline",
    "disputed_lines",
    "entry_event",
    "entry_payload",
    "hash_id",
    "inbound_payload",
]
