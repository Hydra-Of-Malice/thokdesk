"""Price asks: evaluate inside the owner's bands, escalate to the owner, apply accepted offers.

The price engine decides every number. This flow only routes: an ask on an order line is
evaluated, the customer gets the engine's answer, an OWNER-band ask becomes an owner card whose
buttons carry ``offer_ok.<i>`` / ``offer_no.<i>``, and an offer (an engine counter in the agent
band, or one the owner approved) changes the order only when the customer taps Accept.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from thokdesk.app import notices
from thokdesk.app.lazy import mod
from thokdesk.app.order_ops import apply_offer, offer_applied
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import Language, OrderStatus, PriceBand, ReasonCode
from thokdesk.domain.messages import Button, GateResult, InboundMessage, OutboundMessage
from thokdesk.domain.orders import ExtractionResult, Order
from thokdesk.domain.pricing import NegotiationOutcome, Offer, PriceAsk

if TYPE_CHECKING:
    from thokdesk.app.pipeline import Pipeline

_ACCEPT_TITLES = {
    Language.HINDI: "मंज़ूर है",
    Language.HINGLISH: "Theek hai, manzoor",
    Language.ENGLISH: "Accept offer",
}


def acceptable(outcome: NegotiationOutcome) -> bool:
    """True if the buyer may take the outcome's counter offer with one tap: an engine counter in
    the AGENT band, the engine's standing counter while the owner decides (OWNER band), or a
    price the owner approved. AUTO and REJECT counters are the normal rate: nothing to accept.
    Once the owner declines, the order stays at the standard rate (as the shop is told)."""
    if outcome.counter_offer is None or ReasonCode.OWNER_REJECTED in outcome.reason_codes:
        return False
    if ReasonCode.OWNER_APPROVED in outcome.reason_codes:
        return True
    return outcome.band in (PriceBand.AGENT, PriceBand.OWNER)


class NegotiationFlow:
    """Price-ask handling for the pipeline."""

    def __init__(self, pipeline: Pipeline) -> None:
        self.p = pipeline

    def evaluate(self, order: Order, customer: Customer) -> tuple[Order, list[int]]:
        """Evaluate every line that carries an asked price. Returns the order with the new
        outcomes appended and their indexes in ``order.negotiations``."""
        negotiations = list(order.negotiations)
        new: list[int] = []
        for line in order.lines:
            asked = line.draft.asked_unit_price_paise
            if not asked or line.quote is None:
                continue
            rounds = sum(1 for n in negotiations if n.ask.sku_id == line.quote.sku_id)
            ask = PriceAsk(
                customer_id=customer.customer_id,
                sku_id=line.quote.sku_id,
                unit=line.quote.unit,
                qty=line.quote.qty,
                asked_unit_price_paise=asked,
                raw_text=line.draft.raw_text,
                round=rounds + 1,
            )
            negotiations.append(self.p.engine.evaluate_ask(ask, customer))
            new.append(len(negotiations) - 1)
        if not new:
            return order, []
        return order.model_copy(update={"negotiations": negotiations}), new

    def announce(self, order: Order, indexes: list[int], customer: Customer) -> list[GateResult]:
        """Send the engine's answer for each new outcome, and an owner card when needed."""
        results: list[GateResult] = []
        for i in indexes:
            outcome = order.negotiations[i]
            results += self._send_outcome(order, outcome, customer)
            if outcome.needs_owner:
                remap = {"approve": f"offer_ok.{i}", "reject": f"offer_no.{i}"}
                results += self.p.owner_card(self.p.stored_decision(order), remap=remap)
        return results

    def follow_up(
        self,
        message: InboundMessage,
        customer: Customer,
        extraction: ExtractionResult,
        language: Language,
    ) -> list[GateResult]:
        """A bare counter ("125 final karo") continues the latest open negotiation."""
        p = self.p
        asked = next(
            (d.asked_unit_price_paise for d in extraction.lines if d.asked_unit_price_paise), None
        )
        candidates = [
            o
            for o in p.store.open_orders_for(customer.customer_id)
            if o.negotiations and o.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION
        ]
        if not asked or not candidates:
            return p.notify("price_which_item", message, language)
        latest = max(candidates, key=lambda o: o.updated_at)
        with p.order_lock(latest.order_id):
            order = p.store.get_order(latest.order_id) or latest
            last = order.negotiations[-1]
            ask = last.ask.model_copy(
                update={
                    "asked_unit_price_paise": asked,
                    "raw_text": message.text or "",
                    "round": last.ask.round + 1,
                }
            )
            outcome = p.engine.evaluate_ask(ask, customer)
            order = p.move(
                order.model_copy(
                    update={
                        "negotiations": [*order.negotiations, outcome],
                        "source_message_ids": [*order.source_message_ids, message.message_id],
                    }
                ),
                order.status,
            )
            p.save(
                order,
                "negotiation",
                {"band": outcome.band, "round": ask.round, "needs_owner": outcome.needs_owner},
            )
            results = self.announce(order, [len(order.negotiations) - 1], customer)
            return results + p.reply(p.stored_decision(order), customer)

    def owner_decision(
        self, order: Order, index: int | None, *, approve: bool, channel: str
    ) -> list[GateResult]:
        """The owner approves (at the engine's recommendation) or declines a pending ask."""
        p = self.p
        if (
            index is None
            or index >= len(order.negotiations)
            or not order.negotiations[index].needs_owner
        ):
            return p.owner_note(
                "No price request is waiting on that card.",
                order_id=order.order_id,
                channel=channel,
            )
        outcome = order.negotiations[index]
        customer = p.world.customer(order.customer_id)
        if approve:
            price = outcome.owner_recommendation_paise or outcome.ask.asked_unit_price_paise
            try:
                offer = p.engine.owner_approve(outcome, price)  # never with override_floor
            except mod("pricing").PricingError as exc:
                return self._owner_must_choose(order, index, price, exc, channel)
            updated = outcome.model_copy(
                update={
                    "counter_offer": offer,
                    "needs_owner": False,
                    "reason_codes": [*outcome.reason_codes, ReasonCode.OWNER_APPROVED],
                }
            )
        else:
            updated = outcome.model_copy(
                update={
                    "needs_owner": False,
                    "reason_codes": [*outcome.reason_codes, ReasonCode.OWNER_REJECTED],
                }
            )
        negotiations = list(order.negotiations)
        negotiations[index] = updated
        order = p.move(order.model_copy(update={"negotiations": negotiations}), order.status)
        event = "offer_approved" if approve else "offer_declined"
        p.save(
            order,
            event,
            {
                "index": index,
                "via": channel,
                "price_paise": updated.counter_offer.unit_price_paise
                if updated.counter_offer
                else None,
            },
        )
        if approve:
            results = self._send_outcome(order, updated, customer)
        else:
            out = notices.notice(
                "offer_declined",
                to=customer.wa_id,
                language=order.language,
                order_id=order.order_id,
            )
            results = p.release(out, order=order, channel=order.channel)
            if order.status is OrderStatus.AWAITING_CUSTOMER_CONFIRMATION:
                results += p.reply(p.stored_decision(order), customer)
        return results + p.owner_note(
            f"{'Approved' if approve else 'Declined'} the price request on {order.order_id} "
            f"for {customer.shop_name}.",
            order_id=order.order_id,
            channel=channel,
        )

    def accept(self, order: Order, customer: Customer) -> list[GateResult] | None:
        """The customer accepts the latest open offer. ``None`` if there is none to accept."""
        p = self.p
        offer = self._open_offer(order)
        if offer is None:
            return None
        updated = apply_offer(order, offer)
        if updated is None:
            return None
        order = p.move(updated, updated.status)
        p.save(
            order,
            "offer_accepted",
            {
                "offer_id": offer.offer_id,
                "price_paise": offer.unit_price_paise,
                "reason": ReasonCode.PRICE_ASK_ACCEPTED,
            },
        )
        return p.reply(p.stored_decision(order), customer)

    def _owner_must_choose(
        self, order: Order, index: int, price: int, error: Exception, channel: str
    ) -> list[GateResult]:
        """The engine refused the price (below the floor or above MRP): nothing changes, the
        request stays pending, and the owner is told to decline it or settle it by phone."""
        p = self.p
        p.audit(
            "offer_refused",
            {"index": index, "price_paise": price, "error": type(error).__name__},
            order_id=order.order_id,
        )
        return p.owner_note(
            f"The price request on {order.order_id} cannot be approved at that price "
            f"({error}). Decline it, or call the shop and agree a price yourself.",
            order_id=order.order_id,
            channel=channel,
        )

    def _open_offer(self, order: Order) -> Offer | None:
        for outcome in reversed(order.negotiations):
            offer = outcome.counter_offer
            if offer is None or not acceptable(outcome) or offer_applied(order, offer):
                continue
            if self.p.engine.verify_offer(offer):  # False if expired or from an old price list
                return offer
        return None

    def _send_outcome(
        self, order: Order, outcome: NegotiationOutcome, customer: Customer
    ) -> list[GateResult]:
        replies = mod("replies")
        message: OutboundMessage = replies.render_negotiation(
            outcome, language=order.language, catalogue=self.p.world.catalogue, to=customer.wa_id
        )
        if acceptable(outcome) and not message.buttons:
            accept = Button(id="accept", title=_ACCEPT_TITLES[order.language])
            message = message.model_copy(update={"buttons": [accept]})
        return self.p.release(
            message,
            order=order,
            channel=order.channel,
            allowances=replies.Allowances.for_negotiation(outcome),
        )
