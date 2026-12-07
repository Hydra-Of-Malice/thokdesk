"""``thokdesk demo``: a scripted, fully offline conversation through the real pipeline.

Fake providers, an in-memory SQLite store and the synthetic world. A shop orders its usual items
in Hinglish, answers any question by tapping the first option and confirms the read-back; the
owner approves (lifting a credit hold first if there is one); an unregistered number asks for
rates; the owner freezes the bot, a shop message goes unanswered, and the bot is unfrozen.
"""

from __future__ import annotations

import itertools
import secrets
from datetime import UTC, datetime

from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.channels.buttons import verify_button
from thokdesk.config import Settings
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import InputKind, Language, OrderStatus, SenderTier, UnitKind
from thokdesk.domain.messages import Button, GateResult, InboundMessage
from thokdesk.domain.orders import Order

UNKNOWN_NUMBER = "919999900000"  # not in the synthetic customer list
_UNIT_WORDS = {UnitKind.CASE: "peti", UnitKind.INNER: "dabba"}
_MAX_STEPS = 6
_SHOP_TURN = frozenset(
    {OrderStatus.NEEDS_CLARIFICATION, OrderStatus.AWAITING_CUSTOMER_CONFIRMATION}
)
_OWNER_TURN = frozenset({OrderStatus.HELD, OrderStatus.AWAITING_OWNER_APPROVAL})


def demo_settings() -> Settings:
    """Offline settings: fake providers, in-memory database, no WhatsApp, throwaway secrets."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        thokdesk_provider_mode="fake",
        database_url="sqlite:///:memory:",
        neo4j_uri="",
        thokdesk_kill_switch=False,
        whatsapp_provider="meta",
        whatsapp_access_token="",
        whatsapp_phone_number_id="",
        owner_wa_id="",
        button_hmac_secret=secrets.token_hex(16),
        offer_hmac_secret=secrets.token_hex(16),
    )


class DemoChat:
    """Sends scripted messages through the pipeline and keeps a printable transcript."""

    def __init__(self, runtime: Runtime, shop: Customer) -> None:
        self.rt = runtime
        self.shop = shop
        self.lines: list[str] = []
        self._ids = itertools.count(1)
        self._buttons: dict[str, list[Button]] = {}

    def say(self, sender_id: str, text: str) -> list[GateResult]:
        """``sender_id`` types ``text``."""
        return self._send(sender_id, InputKind.TEXT, text, None)

    def tap(self, sender_id: str, button: Button) -> list[GateResult]:
        """``sender_id`` taps ``button``."""
        return self._send(sender_id, InputKind.BUTTON, button.title, button.id)

    def button(self, recipient: str, action: str | None = None) -> Button | None:
        """The latest button sent to ``recipient`` (the first one, or the one for ``action``)."""
        for button in self._buttons.get(recipient, []):
            tap = verify_button(button.id, self.rt.pipeline.secret)
            if action is None or (tap is not None and tap.action == action):
                return button
        return None

    def note(self, text: str) -> None:
        """Add a narrator line."""
        self.lines.append(f"-- {text}")

    def _send(
        self, sender_id: str, kind: InputKind, text: str, payload: str | None
    ) -> list[GateResult]:
        verb = "taps" if kind is InputKind.BUTTON else "says"
        self.lines.append(f"{self._who(sender_id)} {verb}: {text}")
        message = InboundMessage(
            message_id=f"demo-{next(self._ids)}",
            channel="webchat",
            sender_id=sender_id,
            received_at=datetime.now(tz=UTC),
            kind=kind,
            text=text,
            button_payload=payload,
        )
        results = self.rt.pipeline.handle(message)
        for result in results:
            self._show(result)
        if not results:
            self.lines.append("    (no reply)")
        return results

    def _show(self, result: GateResult) -> None:
        message = result.message
        to = self._who(message.to)
        if not result.released:
            codes = ", ".join(code.value for code in result.reason_codes)
            self.lines.append(f"    [held by the outbound gate: {codes}] (to {to})")
            return
        body = message.text.replace("\n", "\n      ")
        self.lines.append(f"    desk -> {to}: {body}")
        if message.buttons:
            self._buttons[message.to] = list(message.buttons)
            self.lines.append("      " + "  ".join(f"[{b.title}]" for b in message.buttons))

    def _who(self, wa_id: str) -> str:
        if wa_id == self.rt.pipeline.owner_id:
            return "owner"
        if wa_id == self.shop.wa_id:
            return self.shop.shop_name
        return "unknown number"


def pick_shop(runtime: Runtime) -> Customer:
    """A registered Hinglish-speaking shop with some purchase history."""
    known = [c for c in runtime.world.customers if c.sender_tier is SenderTier.KNOWN]
    for customer in known:
        if (
            customer.preferred_language is Language.HINGLISH
            and len(runtime.world.history(customer.customer_id).items) >= 2
        ):
            return customer
    if not known:
        raise RuntimeError("the synthetic world has no registered shops")
    return known[0]


def order_text(runtime: Runtime, shop: Customer) -> str:
    """The shop's two most frequent items in their usual quantities, written the way a shop
    would ("parle g 5 wala 3 peti, ...")."""
    skus = runtime.world.catalogue.by_id()
    items = sorted(
        runtime.world.history(shop.customer_id).items.values(),
        key=lambda item: item.times_ordered,
        reverse=True,
    )
    parts: list[str] = []
    for item in items:
        sku = skus.get(item.sku_id)
        if sku is None or not sku.active:
            continue
        by_case = item.median_qty_pieces >= sku.pieces_per_case or not sku.pieces_per_inner
        unit = UnitKind.CASE if by_case else UnitKind.INNER
        per_unit = sku.pieces_per_case if by_case else int(sku.pieces_per_inner or 1)
        qty = max(1, round(item.median_qty_pieces / per_unit))
        name = sku.aliases[0] if sku.aliases else sku.name
        parts.append(f"{name} {qty} {_UNIT_WORDS[unit]}")
        if len(parts) == 2:
            break
    return ", ".join(parts) or "Parle-G 2 peti"


def latest_order(runtime: Runtime, shop: Customer) -> Order | None:
    """The shop's most recently updated order."""
    orders = [o for o in runtime.store.list_orders() if o.customer_id == shop.customer_id]
    return max(orders, key=lambda o: o.updated_at, default=None)


def run_demo(runtime: Runtime | None = None) -> list[str]:
    """Run the scripted conversation and return the transcript lines."""
    rt = runtime or build_runtime(demo_settings())
    rt.pipeline.prepare()
    shop = pick_shop(rt)
    owner = rt.pipeline.owner_id
    chat = DemoChat(rt, shop)
    chat.note(f"{shop.shop_name} ({shop.area}) sends an order on WhatsApp")
    chat.say(shop.wa_id, order_text(rt, shop))
    for _ in range(_MAX_STEPS):
        order = latest_order(rt, shop)
        if order is None:
            break
        if order.status in _SHOP_TURN and (button := chat.button(shop.wa_id)) is not None:
            chat.tap(shop.wa_id, button)
        elif order.status in _OWNER_TURN and (button := chat.button(owner, "approve")):
            chat.tap(owner, button)
        else:
            break
    final = latest_order(rt, shop)
    if final is not None:
        chat.note(f"order {final.order_id} is now {final.status.value} (version {final.version})")
    chat.note("an unregistered number asks for rates")
    chat.say(UNKNOWN_NUMBER, "Namaste, Parle-G ka rate kya hai?")
    chat.note("the owner freezes the bot; nothing reaches customers until it is unfrozen")
    chat.say(owner, "BOT BAND")
    chat.say(shop.wa_id, "aur 1 peti bhej do")
    chat.say(owner, "BOT CHALU")
    chat.note(f"audit chain intact: {rt.store.verify_audit_chain()}")
    return chat.lines
