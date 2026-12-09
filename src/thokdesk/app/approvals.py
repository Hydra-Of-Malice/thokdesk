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

import logging
import re
from typing import TYPE_CHECKING, Any

from thokdesk.app import notices
from thokdesk.app.clarify import resolve_choice
from thokdesk.app.order_ops import decision_from
from thokdesk.app.records import OVERRIDE_EVENT, latest_payload, owner_overrode
from thokdesk.channels.buttons import ButtonAction, verify_button
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import Language, OrderStatus, ReasonCode
from thokdesk.domain.messages import GateResult, InboundMessage
from thokdesk.domain.orders import Order
from thokdesk.orders import CREDIT_RECHECK_FAILED
from thokdesk.pricing import format_inr

if TYPE_CHECKING:
    from thokdesk.app.pipeline import Pipeline

log = logging.getLogger(__name__)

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
# Holds the owner's approve button cannot lift: only a credit hold can be overridden.
_NON_CREDIT_HOLDS = frozenset({ReasonCode.UNKNOWN_SENDER, ReasonCode.BLOCKED_SENDER})
_AFTER_OVERRIDE = {
    OrderStatus.AWAITING_CUSTOMER_CONFIRMATION: "the shop will confirm the read-back and it "
    "will come back to you for approval.",
    OrderStatus.NEEDS_CLARIFICATION: "the shop must first answer the open questions; after it "
    "confirms the read-back it will come back to you for approval.",
    OrderStatus.REJECTED: "but nothing on it can be supplied now, so the shop was told.",
    OrderStatus.HELD: "but it is still held; see the new card.",
}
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
        if message.button_payload is None:
            p.audit(
                "button_rejected",
                {
                    "why": "option_unavailable",
                    "message_id": message.message_id,
                    "reason": ReasonCode.STALE_BUTTON,
                },
            )
            return self._stale(message, customer, language)
        tap = verify_button(message.button_payload, p.secret)
        if tap is None:
            p.audit("button_rejected", {"why": "bad_signature", "message_id": message.message_id})
            return self._stale(message, customer, language)
        with p.order_lock(tap.order_id):
            order = p.store.get_order(tap.order_id)
            if order is None:
                p.audit("button_rejected", {"why": "unknown_order", "order": tap.order_id})
                return self._stale(message, customer, language)
            action = canonical(tap.action)
            if (
                customer is None
                and not p.is_owner(message.sender_id)
                and not (
                    p.menu is not None
                    and p.menu.is_seller(message.sender_id)
                    and p.is_guest_order(order)
                )
            ):
                # A demo seller (a stranger who typed the demo code) decides guest orders only.
                p.audit(
                    "button_rejected",
                    {"why": "not_allowed", "action": tap.action, "by_owner": False},
                    order_id=order.order_id,
                )
                return p.notify("not_allowed", message, language)
            # A guest demo shop also plays the owner, for its own orders only.
            by_owner = customer is None or (
                action in OWNER_ACTIONS
                and p.guests is not None
                and p.guests.is_guest(customer)
                and order.customer_id == customer.customer_id
            )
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
                f"Edit {order.order_id} on the dashboard (/owner/orders/{order.order_id}) or "
                f"with POST /api/v1/orders/{order.order_id}/edit; the shop then confirms again.",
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
        """Approve and invoice, unless the credit recheck in the same transaction holds it."""
        p = self.p
        customer = p.world.customer(order.customer_id)
        order = p.store.approve_order(
            order,
            customer,
            p.world.catalogue,
            p.world.today,
            channel=channel,
            policy=p.rules_policy,
            owner_credit_override=owner_overrode(p.store, order.order_id),
        )
        if order.status is OrderStatus.HELD:
            return self._held_at_approval(order, customer, channel)
        if p.on_order_approved is not None:
            try:
                p.on_order_approved(order)
            except Exception:
                log.exception("purchase graph update failed for order %s", order.order_id)
        results = p.confirm_approved(order, customer)
        return results + self._owner_note(
            f"Approved {order.order_id} for {customer.shop_name}.", order, channel
        )

    def _held_at_approval(self, order: Order, customer: Customer, channel: str) -> list[GateResult]:
        """The credit recheck at approval failed: the store held the order and issued nothing.

        It is now an ordinary credit hold. The figures the store audited become the decision
        record, the shop gets the usual hold notice through the gate, and the owner gets a new
        card (its Approve lifts the hold as for any credit hold) and a note with the figures.
        """
        p = self.p
        recheck = latest_payload(p.store.audit_log(order.order_id), CREDIT_RECHECK_FAILED)
        explanation = [
            *recheck.get("explanation", []),
            "Decision: HOLD. Credit was checked again at approval and failed, so nothing was "
            "invoiced. The owner must lift the credit hold before the order can be approved.",
        ]
        decision = decision_from(order, explanation=explanation)
        p.audit(
            "decision",
            {
                "status": order.status,
                "version": order.version,
                "action": decision.action,
                "reason_codes": decision.reason_codes,
                "explanation": explanation,
                "clarifications": [],
            },
            order_id=order.order_id,
        )
        results = p.reply(decision, customer)
        return results + self._owner_note(recheck_note(order, customer, recheck), order, channel)

    def _override_hold(self, order: Order, channel: str) -> list[GateResult]:
        """The owner lifts a credit hold.

        The override is recorded first (an ``owner_override`` audit event, which every later
        decision on this order passes to ``rules.decide`` as ``owner_credit_override``). Then
        the order is decided again: the credit rules no longer hold it, but every other rule
        still applies, so the shop gets its open questions or the read-back, and a confirmed
        order comes back to the owner for the final approval (HELD -> AWAITING_OWNER_APPROVAL
        -> AWAITING_CUSTOMER_CONFIRMATION -> wherever the decision sends it). A hold for a
        reason other than credit is not lifted here.
        """
        p = self.p
        other = [code.value for code in order.reason_codes if code in _NON_CREDIT_HOLDS]
        if other:
            return self._owner_note(
                f"{order.order_id} is held for {', '.join(other)}, not credit, so it cannot be "
                "approved from here. Reject it, or check the sender first.",
                order,
                channel,
            )
        customer = p.world.customer(order.customer_id)
        p.audit(
            OVERRIDE_EVENT,
            {"reason": ReasonCode.OWNER_CREDIT_OVERRIDE, "via": channel, "version": order.version},
            order_id=order.order_id,
        )
        order = p.move(order, OrderStatus.AWAITING_OWNER_APPROVAL, ReasonCode.OWNER_CREDIT_OVERRIDE)
        order = p.move(order, OrderStatus.AWAITING_CUSTOMER_CONFIRMATION)
        decision = p.decide(order, customer)
        p.save_decision(decision)
        results = p.reply(decision, customer)
        after = _AFTER_OVERRIDE.get(decision.order.status, "the shop has been told.")
        return results + self._owner_note(
            f"Credit hold lifted on {order.order_id} for {customer.shop_name}; {after}",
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


def recheck_note(order: Order, customer: Customer, recheck: dict[str, Any]) -> str:
    """The owner's note when the credit recheck at approval held ``order``, from the figures
    the store audited (``CREDIT_RECHECK_FAILED``)."""
    reasons = {str(code) for code in recheck.get("reasons", [])}
    parts = [
        f"{order.order_id} for {customer.shop_name} was not approved: credit was checked again "
        "at approval and failed."
    ]
    if ReasonCode.CREDIT_LIMIT_EXCEEDED.value in reasons:
        before = format_inr(int(recheck.get("outstanding_before_paise", 0)))
        value = format_inr(int(recheck.get("order_value_paise", 0)))
        after = format_inr(int(recheck.get("outstanding_after_paise", 0)))
        limit = format_inr(int(recheck.get("credit_limit_paise", 0)))
        parts.append(
            f"Outstanding is now {before}; with this order ({value}) it would be {after}, "
            f"above the limit of {limit}."
        )
    if ReasonCode.OVERDUE_INVOICE.value in reasons:
        days = int(recheck.get("oldest_overdue_days", 0))
        overdue = format_inr(int(recheck.get("overdue_paise", 0)))
        parts.append(f"The oldest unpaid invoice is {days} days past due ({overdue} overdue).")
    parts.append(
        "It is held and was not invoiced. Approve it on the new card to lift the credit hold, "
        "or reject it."
    )
    return " ".join(parts)
