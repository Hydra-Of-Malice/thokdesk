"""Credit position of a shop: ledger summary and the credit-hold rules."""

from __future__ import annotations

from datetime import date

from thokdesk.domain import Customer, Invoice, LedgerSummary, ReasonCode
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
