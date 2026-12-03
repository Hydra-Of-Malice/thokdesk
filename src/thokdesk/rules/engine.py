"""The decision engine: per-line decisions, order-level rules and the overall action.

``decide`` is pure. It never changes the order's status or version (``thokdesk.orders.transition``
does that) and never writes anywhere. Calling it again on its own output gives the same result.
"""

from __future__ import annotations

from thokdesk.domain import (
    Catalogue,
    Clarification,
    Decision,
    LineStatus,
    Order,
    OrderAction,
    OrderLine,
    ReasonCode,
    SenderTier,
)
from thokdesk.pricing import format_inr
from thokdesk.rules import clarify, explain
from thokdesk.rules.context import DecisionContext
from thokdesk.rules.ledger import credit_hold_reasons
from thokdesk.rules.lines import READING_CODES, LineEnv, decide_line, dedupe
from thokdesk.rules.policy import RulesPolicy
from thokdesk.rules.quoter import Quoter

R = ReasonCode

# Order codes derived here; dropped and recomputed on every run.
_ORDER_RULE_CODES = frozenset(
    {R.CREDIT_LIMIT_EXCEEDED, R.OVERDUE_INVOICE, R.BELOW_MOV, R.OWNER_CREDIT_OVERRIDE}
)
# Order codes that put the whole order on hold for the owner.
_HOLD_CODES = frozenset(
    {R.CREDIT_LIMIT_EXCEEDED, R.OVERDUE_INVOICE, R.UNKNOWN_SENDER, R.BLOCKED_SENDER}
)
_SENDER_CODES = {SenderTier.UNKNOWN: R.UNKNOWN_SENDER, SenderTier.BLOCKED: R.BLOCKED_SENDER}


def decide(
    order: Order,
    ctx: DecisionContext,
    engine: Quoter,
    catalogue: Catalogue,
    *,
    policy: RulesPolicy | None = None,
) -> Decision:
    """Decide what to do with ``order``: ACCEPT, PART_FILL, ASK, HOLD or REJECT.

    Per line: an unmatched SKU, a disputed reading, an unusable quantity or a quantity far above
    the shop's history becomes a ``Clarification``; otherwise stock gives a full fill, a part
    fill or out of stock, and the filled quantity is priced by ``engine.quote_line``.

    Per order: credit (limit and overdue days) and sender tier can put the order on HOLD, and
    the MOV is checked once nothing is left to ask. ``ctx.owner_credit_override`` lifts only the
    credit part of a hold (``OWNER_CREDIT_OVERRIDE``); every question is still asked.
    ``ctx.readings`` become the options of a whole-message reading question.

    Precedence: HOLD > ASK > REJECT (nothing can be supplied) > PART_FILL > ACCEPT. The
    returned order carries line statuses, fills, quotes, the subtotal and reason codes; its
    status and version are unchanged.
    """
    env = LineEnv(ctx, engine, catalogue.by_id(), policy or RulesPolicy(), order.language)
    remaining = {sku_id: level.available_pieces for sku_id, level in ctx.stock.items()}
    outcomes = [decide_line(line, env, remaining) for line in order.lines]
    lines = [outcome.line for outcome in outcomes]
    questions = [o.question for o in outcomes if o.question is not None]
    notes = [note for outcome in outcomes for note in outcome.notes]
    subtotal = sum(line.quote.line_total_paise for line in lines if line.quote is not None)

    order_codes, order_questions, order_notes = _order_checks(order, subtotal, questions, env)
    questions += order_questions
    notes += order_notes
    action = _action(order_codes, questions, lines)

    active = [line for line in lines if line.status is not LineStatus.REMOVED]
    full = sum(1 for line in active if line.status is LineStatus.OK)
    notes.append(explain.summary_line(action, len(active), full, subtotal))
    line_codes = [code for line in lines for code in line.reason_codes]
    return Decision(
        order=order.model_copy(
            update={"lines": lines, "subtotal_paise": subtotal, "reason_codes": order_codes}
        ),
        action=action,
        clarifications=questions,
        reason_codes=dedupe([*order_codes, *line_codes]),
        explanation=notes,
    )


def _order_checks(
    order: Order, subtotal: int, line_questions: list[Clarification], env: LineEnv
) -> tuple[list[ReasonCode], list[Clarification], list[str]]:
    """Order-level questions and rules. Returns (order codes, questions, explanation lines)."""
    customer, ledger, policy = env.ctx.customer, env.ctx.ledger, env.policy
    codes = [c for c in order.reason_codes if c not in _ORDER_RULE_CODES]
    questions: list[Clarification] = []
    notes: list[str] = []
    if READING_CODES.intersection(codes):
        questions.append(clarify.order_reading_question(order, env.ctx.readings, policy))
        notes.append("The two readings of this message disagree; asking the buyer to confirm.")
    forwarded = policy.ask_on_forwarded and R.FORWARDED_MESSAGE in codes
    if R.POSSIBLE_DUPLICATE_ORDER in codes or forwarded:
        questions.append(clarify.duplicate_question(order, policy))
        notes.append("This looks like a repeated or forwarded order; asking if it is new.")

    sender_code = _SENDER_CODES.get(customer.sender_tier)
    if sender_code is not None:
        codes.append(sender_code)
    if R.UNKNOWN_SENDER in codes:
        notes.append("The sender is not a verified customer; the owner must review the order.")
    if R.BLOCKED_SENDER in codes:
        notes.append("The sender is blocked; the order is held.")

    credit_codes = credit_hold_reasons(customer, ledger, subtotal, policy)
    for code in credit_codes:
        if code is R.CREDIT_LIMIT_EXCEEDED:
            notes.append(explain.credit_limit_line(customer, ledger, subtotal))
        else:
            notes.append(explain.overdue_line(ledger, policy.overdue_grace_days))
    if credit_codes and env.ctx.owner_credit_override:
        codes.append(R.OWNER_CREDIT_OVERRIDE)  # the facts stay in the notes; the hold does not
        notes.append(explain.credit_override_line())
    else:
        codes.extend(credit_codes)

    if subtotal > 0 and not line_questions and not questions:
        for code in env.engine.check_mov(customer, subtotal):
            codes.append(code)
            if code is R.BELOW_MOV:
                notes.append(
                    f"Order value {format_inr(subtotal)} is below the minimum order value for "
                    "this shop; the standard rate applies."
                )
    return dedupe(codes), questions, notes


def _action(
    order_codes: list[ReasonCode], questions: list[Clarification], lines: list[OrderLine]
) -> OrderAction:
    if _HOLD_CODES.intersection(order_codes):
        return OrderAction.HOLD
    if questions:
        return OrderAction.ASK
    active = [line for line in lines if line.status is not LineStatus.REMOVED]
    if not any(line.filled_pieces for line in active):
        return OrderAction.REJECT
    if any(line.status in (LineStatus.PART_FILLED, LineStatus.OUT_OF_STOCK) for line in active):
        return OrderAction.PART_FILL
    return OrderAction.ACCEPT
