"""Credit position of a shop: ledger summary and the credit-hold rules."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict

from thokdesk.domain import Customer, Invoice, LedgerSummary, ReasonCode
from thokdesk.rules import explain
from thokdesk.rules.policy import RulesPolicy


def ledger_summary(customer: Customer, invoices: list[Invoice], today: date) -> LedgerSummary:
    """Summarise ``customer``'s unpaid invoices as of ``today``.

    Invoices of other customers and fully paid invoices are ignored. ``oldest_overdue_days`` is
    the largest number of days any unpaid invoice is past its due date (0 if none is overdue).
    ``open_invoices`` is sorted by due date, oldest first.
    """
    unpaid = sorted(
        (
            inv
            for inv in invoices
            if inv.customer_id == customer.customer_id and inv.outstanding_paise > 0
        ),
        key=lambda inv: (inv.due_on, inv.invoice_id),
    )
    overdue = [inv for inv in unpaid if inv.days_overdue(today) > 0]
    return LedgerSummary(
        customer_id=customer.customer_id,
        as_of=today,
        outstanding_paise=sum(inv.outstanding_paise for inv in unpaid),
        overdue_paise=sum(inv.outstanding_paise for inv in overdue),
        oldest_overdue_days=max((inv.days_overdue(today) for inv in overdue), default=0),
        open_invoices=unpaid,
    )


def credit_hold_reasons(
    customer: Customer, ledger: LedgerSummary, order_value_paise: int, policy: RulesPolicy
) -> list[ReasonCode]:
    """Return the credit rules this order breaks, or ``[]``.

    * ``CREDIT_LIMIT_EXCEEDED``: outstanding + this order > the customer's credit limit.
    * ``OVERDUE_INVOICE``: the oldest unpaid invoice is more than
      ``policy.overdue_grace_days`` days past its due date. ``due_on`` already includes the
      customer's credit days, so they are not added again.
    """
    reasons: list[ReasonCode] = []
    if ledger.outstanding_paise + order_value_paise > customer.credit_limit_paise:
        reasons.append(ReasonCode.CREDIT_LIMIT_EXCEEDED)
    if ledger.oldest_overdue_days > policy.overdue_grace_days:
        reasons.append(ReasonCode.OVERDUE_INVOICE)
    return reasons


class CreditCheck(BaseModel):
    """One run of the credit rules for an order, with the figures they used.

    ``outstanding_paise`` is the shop's unpaid balance before this order and
    ``exposure_paise`` the balance once the order is invoiced. ``reasons`` is what
    :func:`credit_hold_reasons` returned (empty when the order may be committed), and
    ``explanation`` has one English line per reason, the same lines ``decide`` writes.
    """

    model_config = ConfigDict(frozen=True)

    customer_id: str
    as_of: date
    order_value_paise: int
    outstanding_paise: int
    exposure_paise: int
    credit_limit_paise: int
    overdue_paise: int
    oldest_overdue_days: int
    overdue_grace_days: int
    reasons: list[ReasonCode]
    explanation: list[str]

    @property
    def passed(self) -> bool:
        """True when neither credit rule fires."""
        return not self.reasons


def credit_check(
    customer: Customer, ledger: LedgerSummary, order_value_paise: int, policy: RulesPolicy
) -> CreditCheck:
    """Run the credit rules (:func:`credit_hold_reasons`) and explain what fired.

    ``decide`` calls this for the draft, and ``orders.Store.approve_order`` calls it again on
    the current ledger inside the approval transaction, so both checks are the same code.
    """
    reasons = credit_hold_reasons(customer, ledger, order_value_paise, policy)
    explanation = [
        explain.credit_limit_line(customer, ledger, order_value_paise)
        if code is ReasonCode.CREDIT_LIMIT_EXCEEDED
        else explain.overdue_line(ledger, policy.overdue_grace_days)
        for code in reasons
    ]
    return CreditCheck(
        customer_id=customer.customer_id,
        as_of=ledger.as_of,
        order_value_paise=order_value_paise,
        outstanding_paise=ledger.outstanding_paise,
        exposure_paise=ledger.outstanding_paise + order_value_paise,
        credit_limit_paise=customer.credit_limit_paise,
        overdue_paise=ledger.overdue_paise,
        oldest_overdue_days=ledger.oldest_overdue_days,
        overdue_grace_days=policy.overdue_grace_days,
        reasons=reasons,
        explanation=explanation,
    )
