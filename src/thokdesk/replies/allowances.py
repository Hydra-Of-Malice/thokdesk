"""What a message may mention beyond the order itself, and where each allowance comes from.

The commitment checker always allows the figures of the order it is given (line quantities,
unit prices, line totals, subtotal) and of every *verified* offer. Everything else a reply may
legitimately mention is listed in an ``Allowances`` built from the same inputs the renderer used:

* ledger amounts (the overdue amount named in a credit-hold notice or a payment reminder), the
  MOV threshold;
* the buyer's own words quoted back in a clarification ("Aapne 'do peti' kaha ya 'das peti'?");
* SKUs offered as clarification options;
* the slab (reference) price a negotiation reply anchors on;
* for owner cards only: the buyer's asked price, the engine's recommendation, the shop's name,
  the rules engine's explanation lines, and confirmation wording (the card reports "Shop
  confirmed the read-back" to the owner; that is a status, not a promise to the shop);
* ``approvals``: promise categories (``replies.promises``) that have a recorded approval.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal

from thokdesk.domain import Customer, Decision, LedgerSummary, NegotiationOutcome
from thokdesk.replies.promises import CONFIRMATION


@dataclass(frozen=True, slots=True)
class Allowances:
    """Extra values a message may contain. Immutable; combine with :meth:`merged`."""

    amounts_paise: frozenset[int] = field(default_factory=frozenset)
    numbers: frozenset[Decimal] = field(default_factory=frozenset)
    phrases: tuple[str, ...] = ()
    sku_ids: frozenset[str] = field(default_factory=frozenset)
    approvals: frozenset[str] = field(default_factory=frozenset)

    def merged(self, other: Allowances) -> Allowances:
        """The union of two allowance sets."""
        return Allowances(
            amounts_paise=self.amounts_paise | other.amounts_paise,
            numbers=self.numbers | other.numbers,
            phrases=self.phrases + other.phrases,
            sku_ids=self.sku_ids | other.sku_ids,
            approvals=self.approvals | other.approvals,
        )

    @classmethod
    def for_decision(
        cls,
        decision: Decision,
        *,
        ledger: LedgerSummary | None = None,
        mov_paise: int | None = None,
    ) -> Allowances:
        """Allowances for the customer messages ``render(decision, ...)`` produces.

        Pass the same ``ledger`` and ``mov_paise`` that were given to ``render``.
        """
        amounts = set()
        if ledger is not None:
            amounts.update({ledger.overdue_paise, ledger.outstanding_paise})
        if mov_paise is not None:
            amounts.add(mov_paise)
        phrases: list[str] = []
        sku_ids: set[str] = set()
        for clarification in decision.clarifications:
            phrases.append(clarification.heard_text)
            phrases.extend(clarification.options)
            if clarification.kind == "sku":
                sku_ids.update(clarification.option_values)
        return cls(
            amounts_paise=frozenset(amounts),
            phrases=tuple(p for p in phrases if p.strip()),
            sku_ids=frozenset(sku_ids),
        )

    @classmethod
    def for_owner_card(
        cls,
        decision: Decision,
        *,
        customer: Customer | None = None,
        ledger: LedgerSummary | None = None,
    ) -> Allowances:
        """Allowances for ``render_owner_card(decision, ...)``: the customer allowances plus the
        negotiation figures, the shop's details, the rules engine's explanation lines and the
        ``confirmation`` promise category.

        The card goes to the owner, not the shop: "Shop confirmed the read-back" reports the
        shop's tap and commits the business to nothing. Customer messages never get this
        category from here; they say "pakka" / "confirmed" only once the order is ``APPROVED``.
        """
        amounts: set[int] = set()
        numbers: set[Decimal] = set()
        sku_ids: set[str] = set()
        for outcome in decision.order.negotiations:
            amounts.update({outcome.ask.asked_unit_price_paise, outcome.reference_price_paise})
            if outcome.owner_recommendation_paise is not None:
                amounts.add(outcome.owner_recommendation_paise)
            if outcome.counter_offer is not None:
                amounts.add(outcome.counter_offer.unit_price_paise)
            numbers.add(Decimal(outcome.ask.qty))
            sku_ids.add(outcome.ask.sku_id)
        if ledger is not None:
            numbers.add(Decimal(ledger.oldest_overdue_days))
        phrases = [*decision.explanation, decision.order.customer_id]
        if customer is not None:
            phrases.extend([customer.shop_name, customer.area, customer.customer_id])
        owner_only = cls(
            amounts_paise=frozenset(amounts),
            numbers=frozenset(numbers),
            phrases=tuple(p for p in phrases if p.strip()),
            sku_ids=frozenset(sku_ids),
            approvals=frozenset({CONFIRMATION}),
        )
        return cls.for_decision(decision, ledger=ledger).merged(owner_only)

    @classmethod
    def for_payment_reminder(
        cls,
        ledger: LedgerSummary,
        *,
        numbers: Iterable[int] = (),
        phrases: Iterable[str] = (),
    ) -> Allowances:
        """Allowances for a payment reminder: the ledger's overdue and outstanding amounts (as
        for a credit-hold notice), the plain numbers it states (days overdue, the due date's
        day) and the shop's own names and the owner's UPI id. No promise category is approved:
        a reminder never offers credit, a discount or a new due date."""
        return cls(
            amounts_paise=frozenset({ledger.overdue_paise, ledger.outstanding_paise}),
            numbers=frozenset(Decimal(n) for n in numbers),
            phrases=tuple(p for p in phrases if p.strip()),
        )

    @classmethod
    def for_negotiation(cls, outcome: NegotiationOutcome) -> Allowances:
        """Allowances for ``render_negotiation(outcome, ...)``: the reference (slab) price, the
        asked quantity and the SKU. The counter price must come from a verified offer, so pass
        ``outcome.counter_offer`` in ``offers`` rather than here. The buyer's asked price is
        never allowed in a customer message."""
        return cls(
            amounts_paise=frozenset({outcome.reference_price_paise}),
            numbers=frozenset({Decimal(outcome.ask.qty)}),
            sku_ids=frozenset({outcome.ask.sku_id}),
        )
