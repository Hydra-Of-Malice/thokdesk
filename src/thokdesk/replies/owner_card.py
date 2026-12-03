"""The owner's approval card: one English message per order, with Approve / Reject / Edit.

Layout. A section that would push the card past WhatsApp's 1,024-character button body is left
out; the header and the recommendation always stay; at most 10 line rows are listed::

    Order #A123 · Sharma Kirana Store, Lajpat Nagar
    Decision: HOLD · Total: ₹12,500
    Lines: numbered rows with quantity, unit, product, unit price, line total
    Why: every reason code in plain words
    Credit: outstanding and overdue amounts from the ledger
    Price asks: asked price, slab rate and the engine's suggestion (owner only)
    Asked the shop: the phrases sent back as questions
    Engine notes: the rules engine's explanation lines
    Recommendation: ...
"""

from __future__ import annotations

from thokdesk.domain import (
    Catalogue,
    Customer,
    Decision,
    Language,
    LedgerSummary,
    OutboundMessage,
    ReasonCode,
)
from thokdesk.pricing import format_inr
from thokdesk.replies.buttons import ButtonSigner, make_buttons
from thokdesk.replies.formatting import format_qty
from thokdesk.replies.lines import order_rows, out_of_stock_rows
from thokdesk.replies.templates import en, unit_word

_LIMIT = 1024
_MAX_ITEM_ROWS = 10
_MAX_EXPLANATION_LINES = 6


def render_owner_card(
    decision: Decision,
    *,
    catalogue: Catalogue,
    to: str,
    customer: Customer | None = None,
    ledger: LedgerSummary | None = None,
    button_signer: ButtonSigner | None = None,
) -> OutboundMessage:
    """English approval card for the owner: shop, total, lines, reasons in plain words, the
    recommendation and Approve / Reject / Edit buttons (signed by ``button_signer`` if given).

    Build its allowances with ``Allowances.for_owner_card`` using the same ``customer`` and
    ``ledger``.
    """
    order = decision.order
    shop = f"{customer.shop_name}, {customer.area}" if customer else order.customer_id
    total = format_inr(order.subtotal_paise) if order.subtotal_paise else "not priced yet"
    head = [
        f"Order #{order.order_id} · {shop}",
        f"Decision: {decision.action.value.upper()} · Total: {total}",
    ]
    recommendation = en.RECOMMENDATIONS[decision.action.value]
    if any(outcome.needs_owner for outcome in order.negotiations):
        recommendation += " A price ask needs your call."
    foot = [f"Recommendation: {recommendation}"]
    explanation = decision.explanation[:_MAX_EXPLANATION_LINES]
    sections = [
        _section("Lines:", _item_rows(decision, catalogue)),
        _section("Why:", [f"• {_reason_words(code)}" for code in _reason_codes(decision)]),
        _section("Credit:", _credit_rows(ledger)),
        _section("Price asks:", _ask_rows(decision, catalogue)),
        _section("Asked the shop:", [f"• '{c.heard_text}'" for c in decision.clarifications]),
        _section("Engine notes:", [f"• {line}" for line in explanation]),
    ]
    text = "\n".join(head + _fit([s for s in sections if s], head, foot) + foot)
    buttons = make_buttons(
        [("approve", "Approve"), ("reject", "Reject"), ("edit", "Edit")],
        order_id=order.order_id,
        version=order.version,
        signer=button_signer,
    )
    return OutboundMessage(
        to=to,
        text=text,
        language=Language.ENGLISH,
        kind="owner_card",
        buttons=buttons,
        order_id=order.order_id,
        order_version=order.version,
        reason_codes=_reason_codes(decision),
    )


def _item_rows(decision: Decision, catalogue: Catalogue) -> list[str]:
    order = decision.order
    rows = [
        *order_rows(order, language=Language.ENGLISH, catalogue=catalogue),
        *out_of_stock_rows(order, language=Language.ENGLISH, catalogue=catalogue),
    ]
    if len(rows) > _MAX_ITEM_ROWS:
        rows = [*rows[:_MAX_ITEM_ROWS], "• more lines on the dashboard"]
    return rows


def _credit_rows(ledger: LedgerSummary | None) -> list[str]:
    if ledger is None or (ledger.overdue_paise == 0 and ledger.outstanding_paise == 0):
        return []
    rows = [f"• Outstanding: {format_inr(ledger.outstanding_paise)}"]
    if ledger.overdue_paise:
        rows.append(
            f"• Overdue: {format_inr(ledger.overdue_paise)} "
            f"(oldest {ledger.oldest_overdue_days} days)"
        )
    return rows


def _ask_rows(decision: Decision, catalogue: Catalogue) -> list[str]:
    rows = []
    for outcome in decision.order.negotiations:
        ask = outcome.ask
        name = catalogue.get(ask.sku_id).name
        per = unit_word(Language.ENGLISH, ask.unit)
        qty = f"{format_qty(ask.qty)} {unit_word(Language.ENGLISH, ask.unit, ask.qty)}"
        row = (
            f"• {name}: asked {format_inr(ask.asked_unit_price_paise)} per {per} for {qty}; "
            f"slab rate {format_inr(outcome.reference_price_paise)}"
        )
        if outcome.needs_owner and outcome.owner_recommendation_paise is not None:
            row += f"; suggested {format_inr(outcome.owner_recommendation_paise)}"
        rows.append(row)
    return rows


def _reason_codes(decision: Decision) -> list[ReasonCode]:
    """Decision, order and line reason codes, de-duplicated in first-seen order."""
    codes = [*decision.reason_codes, *decision.order.reason_codes]
    for line in decision.order.lines:
        codes.extend(line.reason_codes)
    return list(dict.fromkeys(codes))


def _reason_words(code: ReasonCode) -> str:
    """A reason code in plain English (the code itself if no wording exists yet)."""
    return en.REASONS.get(code, code.value.replace("_", " "))


def _section(title: str, rows: list[str]) -> list[str]:
    return [title, *rows] if rows else []


def _fit(sections: list[list[str]], head: list[str], foot: list[str]) -> list[str]:
    """Keep, in priority order, each section that still fits the WhatsApp body limit."""
    used = len("\n".join(head + foot)) + 1
    kept: list[str] = []
    for section in sections:
        size = len("\n".join(section)) + 1
        if used + size > _LIMIT:
            continue
        kept.extend(section)
        used += size
    return kept
