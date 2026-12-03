"""Button taps: customer confirm/change/cancel/accept/pick and owner approve/reject/edit.

Every tap is checked in this order before anything changes:

1. the HMAC on the button id verifies (``channels.buttons.verify_button``);
2. the order exists;
3. the tapper may use the action (owner actions only from the owner, customer actions only
   from the shop that owns the order);
4. the version in the button equals the order's current version (otherwise it is stale);
5. the order is in a status where the action makes sense.

All of it runs under a per-order lock, and each state change bumps the order version, so a
double tap or a race between the WhatsApp card and the dashboard changes the order only once.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from thokdesk.app import notices
from thokdesk.app.clarify import resolve_choice
from thokdesk.channels.buttons import ButtonAction, verify_button
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import Language, LineStatus, OrderStatus, ReasonCode
from thokdesk.domain.messages import GateResult, InboundMessage
from thokdesk.domain.orders import Order

if TYPE_CHECKING:
    from thokdesk.app.pipeline import Pipeline

OWNER_ACTIONS = frozenset({"approve", "reject", "edit", "offer_ok", "offer_no"})

_ALIASES = {
    "confirm": "confirm",
    "confirmed": "confirm",
    "yes": "confirm",
    "haan": "confirm",
    "ok": "confirm",
    "sahi": "confirm",
    "place": "confirm",
    "readback_confirm": "confirm",
    "change": "change",
    "badlaav": "change",
    "badlo": "change",
    "modify": "change",
    "cancel": "cancel",
    "radd": "cancel",
    "no": "cancel",
    "nahi": "cancel",
    "accept": "accept",
    "accept_offer": "accept",
    "offer_accept": "accept",
    "approve": "approve",
    "approved": "approve",
    "owner_approve": "approve",
    "reject": "reject",
    "rejected": "reject",
    "owner_reject": "reject",
    "decline": "reject",
    "edit": "edit",
    "owner_edit": "edit",
    "offer_ok": "offer_ok",
    "offer_no": "offer_no",
}
_UNSAFE = re.compile(r"[^A-Za-z0-9_.\-]+")
_OPEN_FOR_CANCEL = frozenset(
    {
        OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
        OrderStatus.NEEDS_CLARIFICATION,
        OrderStatus.AWAITING_OWNER_APPROVAL,
        OrderStatus.HELD,
        OrderStatus.RECEIVED,
    }
)


def action_name(raw_id: str, index: int) -> str:
    """Make a button id from ``replies`` safe to sign (``pick:SKU-1`` -> ``pick.SKU-1``)."""
    cleaned = _UNSAFE.sub(".", raw_id).strip(".")[:48]
    return cleaned or f"opt.{index}"


def canonical(action: str) -> str:
    """Map an action (or its first dotted segment) to a canonical name; unknowns pass through."""
    head = action.split(".", 1)[0].lower()
    return _ALIASES.get(action.lower()) or _ALIASES.get(head) or action


def action_index(action: str) -> int | None:
    """The trailing integer in ``offer_ok.2`` style actions, if any."""
    tail = action.rsplit(".", 1)[-1]
    return int(tail) if tail.isdigit() and "." in action else None


class ButtonFlow:
    """Handles BUTTON messages for the pipeline."""

    def __init__(self, pipeline: Pipeline) -> None:
        self.p = pipeline

    def handle(self, message: InboundMessage, customer: Customer | None) -> list[GateResult]:
        """Process one tap. ``customer`` is ``None`` when the owner tapped."""
        p = self.p
        language = customer.preferred_language if customer else Language.ENGLISH
        tap = verify_button(message.button_payload or "", p.secret)
        if tap is None:
            p.audit("button_rejected", {"why": "bad_signature", "message_id": message.message_id})
            return self._stale(message, customer, language)
        with p.order_lock(tap.order_id):
            order = p.store.get_order(tap.order_id)
            if order is None:
                p.audit("button_rejected", {"why": "unknown_order", "order": tap.order_id})
                return self._stale(message, customer, language)
            action = canonical(tap.action)
            by_owner = customer is None
            allowed = (
                (action in OWNER_ACTIONS)
                if by_owner
                else (action not in OWNER_ACTIONS and order.customer_id == customer.customer_id)
            )
            if not allowed:
                p.audit(
                    "button_rejected",
                    {"why": "not_allowed", "action": tap.action, "by_owner": by_owner},
                    order_id=order.order_id,
                )
                return self._not_allowed(message, customer, language)
            if not tap.is_current(order.order_id, order.version):
                p.audit(
                    "button_rejected",
                    {"why": "stale", "tap_version": tap.version, "reason": ReasonCode.STALE_BUTTON},
                    order_id=order.order_id,
                )
                return self._stale(message, customer, order.language, order)
            p.audit(
                "button_tap",
                {"action": tap.action, "by_owner": by_owner, "channel": message.channel},
                order_id=order.order_id,
            )
            if by_owner:
                return self._owner_action(action, order, tap, message)
            return self._customer_action(action, order, tap, message, customer)

    # ------------------------------------------------------------------ customer

    def _customer_action(
        self,
        action: str,
        order: Order,
        tap: ButtonAction,
        message: InboundMessage,
        customer: Customer,
    ) -> list[GateResult]:
        p = self.p
        if action == "accept":
            accepted = p.negotiation.accept(order, customer)
            if accepted is not None:
                return accepted
            action = "confirm"
        if action == "confirm":
            return self._confirm(order, message, customer)
        if action in ("change", "cancel"):
            if order.status not in _OPEN_FOR_CANCEL:
                return self._stale(message, customer, order.language, order)
            was_waiting = order.status is OrderStatus.AWAITING_OWNER_APPROVAL
            order = p.move(order, OrderStatus.CANCELLED)
            p.release_stock(order)
            p.save(order, "customer_cancelled", {"via": action})
            results = p.notify(
                "change_howto" if action == "change" else "cancelled",
                message,
                order.language,
                order,
            )
            if was_waiting:
                results += self._owner_note(
                    f"{customer.shop_name} cancelled {order.order_id}.", order, message.channel
                )
            return results
        return resolve_choice(p, order, tap, message, customer)

    def _confirm(
        self, order: Order, message: InboundMessage, customer: Customer
    ) -> list[GateResult]:
        p = self.p
        if order.status is not OrderStatus.AWAITING_CUSTOMER_CONFIRMATION:
            return self._stale(message, customer, order.language, order)
        order = p.move(order, OrderStatus.AWAITING_OWNER_APPROVAL, ReasonCode.CUSTOMER_CONFIRMED)
        p.save(order, "customer_confirmed", {"reason": ReasonCode.CUSTOMER_CONFIRMED})
        results = p.notify("customer_confirmed", message, order.language, order)
        return results + p.owner_card(p.stored_decision(order))

    # ------------------------------------------------------------------ owner

    def _owner_action(
        self, action: str, order: Order, tap: ButtonAction, message: InboundMessage
    ) -> list[GateResult]:
        p = self.p
        if action in ("offer_ok", "offer_no"):
            return p.negotiation.owner_decision(
                order,
                action_index(tap.action),
                approve=action == "offer_ok",
                channel=message.channel,
            )
        if action == "edit":
            return self._owner_note(
                f"Edit {order.order_id} on the dashboard: /owner/orders/{order.order_id}",
                order,
                message.channel,
            )
        if action == "approve" and order.status is OrderStatus.AWAITING_OWNER_APPROVAL:
            return self._approve(order, message.channel)
        if action == "approve" and order.status is OrderStatus.HELD:
            return self._override_hold(order, message.channel)
        if action == "reject" and order.status in (
            OrderStatus.AWAITING_OWNER_APPROVAL,
            OrderStatus.HELD,
        ):
            return self._reject(order, message.channel)
        return self._owner_note(
            f"{order.order_id} is {order.status.value}; nothing to {action}.",
            order,
            message.channel,
        )

    def _approve(self, order: Order, channel: str) -> list[GateResult]:
        p = self.p
        order = p.move(order, OrderStatus.APPROVED, ReasonCode.OWNER_APPROVED)
        p.reserve_stock(order)  # normally already held since the read-back; idempotent
        p.save(order, "owner_approved", {"reason": ReasonCode.OWNER_APPROVED, "via": channel})
        customer = p.world.customer(order.customer_id)
        results = p.confirm_approved(order, customer)
        return results + self._owner_note(
            f"Approved {order.order_id} for {customer.shop_name}.", order, channel
        )

    def _override_hold(self, order: Order, channel: str) -> list[GateResult]:
        """The owner overrides a hold: the shop gets a read-back to confirm, and the confirmed
        order comes back to the owner for the final approval (HELD -> AWAITING_OWNER_APPROVAL
        -> AWAITING_CUSTOMER_CONFIRMATION). A held order that still has open questions cannot
        be read back yet, so the owner is told instead."""
        p = self.p
        if any(line.status is LineStatus.NEEDS_CLARIFICATION for line in order.lines):
            return self._owner_note(
                f"{order.order_id} still has open questions for the shop, so it cannot be read "
                "back yet. Reject it and ask the shop to resend, or edit it on /owner.",
                order,
                channel,
            )
        order = p.move(order, OrderStatus.AWAITING_OWNER_APPROVAL, ReasonCode.OWNER_APPROVED)
        order = p.move(order, OrderStatus.AWAITING_CUSTOMER_CONFIRMATION)
        p.reserve_stock(order)
        p.save(order, "owner_override", {"reason": ReasonCode.OWNER_APPROVED, "via": channel})
        customer = p.world.customer(order.customer_id)
        results = p.reply(p.stored_decision(order), customer)
        return results + self._owner_note(
            f"Hold lifted on {order.order_id}; {customer.shop_name} will confirm the read-back "
            "and it will come back to you for approval.",
            order,
            channel,
        )

    def _reject(self, order: Order, channel: str) -> list[GateResult]:
        """REJECTED from the approval queue; a held order can only be CANCELLED."""
        p = self.p
        target = OrderStatus.CANCELLED if order.status is OrderStatus.HELD else OrderStatus.REJECTED
        order = p.move(order, target, ReasonCode.OWNER_REJECTED)
        p.release_stock(order)
        p.save(order, "owner_rejected", {"reason": ReasonCode.OWNER_REJECTED, "via": channel})
        customer = p.world.customer(order.customer_id)
        out = notices.notice(
            "rejected", to=customer.wa_id, language=order.language, order_id=order.order_id
        )
        results = p.release(out, order=order, channel=order.channel)
        return results + self._owner_note(f"Rejected {order.order_id}.", order, channel)

    # ------------------------------------------------------------------ helpers

    def _owner_note(self, text: str, order: Order | None, channel: str) -> list[GateResult]:
        return self.p.owner_note(text, order_id=order.order_id if order else None, channel=channel)

    def _stale(
        self,
        message: InboundMessage,
        customer: Customer | None,
        language: Language,
        order: Order | None = None,
    ) -> list[GateResult]:
        if customer is None:
            return self._owner_note(
                "That button is invalid or out of date. Open /owner for the current state.",
                order,
                message.channel,
            )
        return self.p.reason_notice(ReasonCode.STALE_BUTTON, message, language, order)

    def _not_allowed(
        self, message: InboundMessage, customer: Customer | None, language: Language
    ) -> list[GateResult]:
        if customer is None:
            return self._owner_note(
                "That button is for the shop, not for you.", None, message.channel
            )
        return self.p.notify("not_allowed", message, language)
