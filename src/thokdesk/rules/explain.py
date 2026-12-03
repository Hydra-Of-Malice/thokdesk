"""Plain-English explanation lines for ``Decision.explanation`` (owner card and logs).

Money is rendered with ``thokdesk.pricing.format_inr``, the single source of money formatting.
Lines quote at most a short, cut-down piece of the buyer's text, and contain only figures the
engine computed (never cost or floor prices, which the rules module does not see).
"""

from __future__ import annotations

from thokdesk.domain import Customer, LedgerSummary, OrderAction, OrderLine, Sku
from thokdesk.pricing import format_inr

_QUOTE_CHARS = 40


def line_ref(line: OrderLine, sku: Sku | None = None) -> str:
    """``Line 2 "parle ji 5 wala" (Parle-G 70 g)``: the line number, what was heard, the SKU."""
    heard = " ".join(line.draft.raw_text.split())
    if len(heard) > _QUOTE_CHARS:
        heard = heard[: _QUOTE_CHARS - 1].rstrip() + "…"
    ref = f'Line {line.line_no} "{heard}"'
    return f"{ref} ({sku.name})" if sku is not None else ref


def credit_limit_line(customer: Customer, ledger: LedgerSummary, order_value_paise: int) -> str:
    """Why the credit limit rule fired."""
    total = ledger.outstanding_paise + order_value_paise
    return (
        f"Credit limit exceeded: outstanding {format_inr(ledger.outstanding_paise)} + this order "
        f"{format_inr(order_value_paise)} = {format_inr(total)}, above the limit of "
        f"{format_inr(customer.credit_limit_paise)}."
    )


def overdue_line(ledger: LedgerSummary, grace_days: int) -> str:
    """Why the overdue rule fired."""
    return (
        f"Overdue: the oldest unpaid invoice is {ledger.oldest_overdue_days} days past due "
        f"({format_inr(ledger.overdue_paise)} overdue); the allowance is {grace_days} days "
        "past the due date."
    )


def credit_override_line() -> str:
    """Why the credit rules above did not hold the order."""
    return "The owner lifted the credit hold on this order, so the credit rules do not hold it."


def summary_line(action: OrderAction, lines_total: int, lines_full: int, subtotal: int) -> str:
    """The closing ``Decision: ...`` line."""
    match action:
        case OrderAction.HOLD:
            return (
                "Decision: HOLD. A credit or sender rule must be cleared by the owner before "
                "anything is committed."
            )
        case OrderAction.ASK:
            return "Decision: ASK. The buyer must answer before the order can be read back."
        case OrderAction.REJECT:
            return "Decision: REJECT. Nothing on this order can be supplied."
        case OrderAction.PART_FILL:
            return (
                f"Decision: PART_FILL. {lines_full} of {lines_total} lines can be supplied in "
                f"full; subtotal {format_inr(subtotal)}. Read back, then owner approval."
            )
        case _:
            return (
                f"Decision: ACCEPT. All {lines_total} lines matched, in stock and priced; "
                f"subtotal {format_inr(subtotal)}. Read back, then owner approval."
            )
