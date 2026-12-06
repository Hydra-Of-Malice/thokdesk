"""Render decisions, negotiation outcomes and notices as WhatsApp messages.

Customer messages use the buyer's language (``hi`` Devanagari, ``hi-Latn`` Hinglish, ``en``);
the owner card is always English. Rendering is deterministic: templates from
``replies.templates`` filled with figures copied from the Decision, LineQuote or Offer, and
product names from ``Sku.name``. Nothing here calls a model or computes a new figure.

Every message must still pass ``OutboundGate.release`` before it is sent; build the matching
``Allowances`` (``Allowances.for_decision`` / ``for_owner_card`` / ``for_negotiation``) from the
same inputs given here.
"""

from __future__ import annotations

from thokdesk.domain import (
    Button,
    Catalogue,
    Clarification,
    Decision,
    Language,
    LedgerSummary,
    NegotiationOutcome,
    Order,
    OrderAction,
    OrderStatus,
    OutboundMessage,
    PriceBand,
    ReasonCode,
)
from thokdesk.pricing import format_inr
from thokdesk.replies.buttons import ButtonSigner, make_buttons
from thokdesk.replies.formatting import format_qty
from thokdesk.replies.lines import order_rows, out_of_stock_rows
from thokdesk.replies.owner_card import render_owner_card
from thokdesk.replies.templates import clock, has_phrase, phrase, unit_word

WHATSAPP_BODY_LIMIT = 1024  # interactive (button) message body limit
_OWNER_ISSUER = "owner"  # Offer.issued_by for a price the owner approved

_NOTICE_KINDS: dict[ReasonCode, str] = {
    ReasonCode.UNKNOWN_SENDER: "info",
    ReasonCode.PAYMENT_CLAIM_UNVERIFIED: "info",
    ReasonCode.STALE_BUTTON: "info",
    ReasonCode.INJECTION_SUSPECTED: "refusal",
    ReasonCode.NO_APPROVAL_RECORD: "refusal",
}
_SILENT = frozenset({ReasonCode.KILL_SWITCH_ON, ReasonCode.BLOCKED_SENDER})


def render(
    decision: Decision,
    *,
    language: Language,
    catalogue: Catalogue,
    to: str | None = None,
    ledger: LedgerSummary | None = None,
    mov_paise: int | None = None,
    button_signer: ButtonSigner | None = None,
) -> list[OutboundMessage]:
    """Customer messages for a decision.

    * ACCEPT / PART_FILL: a numbered read-back with Haan / Badlav / Cancel buttons (split in two
      if it would exceed WhatsApp's 1,024-character button body), plus MOQ, part-fill and MOV
      notes.
    * ASK: one clarification question per ``Clarification``, options as buttons.
    * HOLD: a credit-hold notice naming the overdue amount from ``ledger``; never offers credit.
    * REJECT: a polite refusal.

    ``to`` defaults to ``decision.order.customer_id``; pass the WhatsApp id when it differs.
    ``mov_paise`` is the shop's minimum order value, shown when the order is ``BELOW_MOV``.
    """
    order = decision.order
    recipient = to or order.customer_id
    codes = list(decision.reason_codes)
    match decision.action:
        case OrderAction.ASK:
            return [
                _clarification(c, decision, language, catalogue, recipient, button_signer)
                for c in decision.clarifications or [Clarification(kind="other", heard_text="")]
            ]
        case OrderAction.HOLD:
            text = _hold_text(decision, language, ledger)
            return [_message(recipient, text, language, "hold_notice", order, reason_codes=codes)]
        case OrderAction.REJECT:
            text = phrase(language, "reject.order")
            return [_message(recipient, text, language, "refusal", order, reason_codes=codes)]
        case _:
            return _readback(decision, language, catalogue, recipient, mov_paise, button_signer)


def render_confirmation(
    order: Order, *, language: Language, catalogue: Catalogue, to: str
) -> OutboundMessage:
    """The final "order pakka" message, sent after the owner approves. Raises ``ValueError``
    unless ``order.status`` is ``APPROVED`` (the commitment checker enforces the same rule)."""
    if order.status is not OrderStatus.APPROVED:
        raise ValueError(f"order {order.order_id} is {order.status}, not approved")
    parts = [
        phrase(language, "confirm.header", order_id=order.order_id),
        *order_rows(order, language=language, catalogue=catalogue),
        phrase(language, "readback.total", total=format_inr(order.subtotal_paise)),
    ]
    return _message(to, "\n".join(parts), language, "confirmation", order)


def render_fulfilment(order: Order, *, to: str) -> OutboundMessage:
    """Render a shop notice for a recorded dispatch or delivery."""
    if order.status is OrderStatus.DISPATCHED:
        kind = "dispatch"
    elif order.status is OrderStatus.DELIVERED:
        kind = "delivery"
    else:
        raise ValueError("fulfilment notice requires recorded dispatch or delivery")
    text = phrase(order.language, f"{kind}.header", order_id=order.order_id)
    return _message(to, text, order.language, kind, order)


def render_negotiation(
    outcome: NegotiationOutcome, *, language: Language, catalogue: Catalogue, to: str
) -> OutboundMessage:
    """Reply to a price ask: the owner's approved rate, accept, counter with its condition, owner
    pending ("main sahab se pooch ke batata hoon"), reject with the slab-price counter, or max
    rounds reached.

    An offer issued by the owner (``Offer.issued_by == "owner"``, part of the signed fields) is
    announced as the owner's approved rate whatever the band or round, with any conditions it
    carries. Prices come from ``outcome.counter_offer`` (falling back to the reference slab
    price); the buyer's asked price is never echoed, and cost, margin and floor are never
    mentioned.
    """
    ask, offer = outcome.ask, outcome.counter_offer
    price = offer.unit_price_paise if offer else outcome.reference_price_paise
    values = {
        "qty": format_qty(ask.qty),
        "unit": unit_word(language, ask.unit, ask.qty),
        "unit_one": unit_word(language, ask.unit),
        "name": catalogue.get(ask.sku_id).name,
        "price": format_inr(price),
        "reference": format_inr(outcome.reference_price_paise),
    }
    codes = set(outcome.reason_codes)
    validity = (
        [phrase(language, "nego.validity", valid=clock(language, offer.valid_until))]
        if offer is not None
        else []
    )
    approval = [phrase(language, "nego.approval")]
    if offer is not None and offer.issued_by == _OWNER_ISSUER:
        parts = [phrase(language, "nego.owner_approved", **values)]
        if offer.conditions:
            condition = _conditions(offer.conditions, language)
            parts.append(phrase(language, "nego.owner_condition", condition=condition))
        parts += [*validity, *approval]
    elif outcome.needs_owner or (outcome.band is PriceBand.AGENT and offer is None):
        parts = [phrase(language, "nego.owner_pending")]
        if offer is not None:
            parts += [phrase(language, "nego.open_offer", **values), *validity]
    elif ReasonCode.MAX_ROUNDS_REACHED in codes:
        parts = [phrase(language, "nego.max_rounds", **values), *validity]
    elif outcome.band is PriceBand.AUTO:
        parts = [phrase(language, "nego.accept", **values), *validity, *approval]
    elif outcome.band is PriceBand.AGENT and offer is not None and offer.conditions:
        condition = _conditions(offer.conditions, language)
        parts = [phrase(language, "nego.counter", condition=condition, **values), *validity]
        parts += approval
    elif ReasonCode.BELOW_MOQ_STANDARD_RATE in codes:
        parts = [phrase(language, "nego.reject_moq", **values), *validity]
    else:
        parts = [phrase(language, "nego.reject", **values), *validity]
    return OutboundMessage(
        to=to,
        text=" ".join(parts),
        language=language,
        kind="negotiation",
        offer_signatures=[offer.signature] if offer and offer.signature else [],
        reason_codes=list(outcome.reason_codes),
    )


def render_notice(
    reason: ReasonCode, *, language: Language, to: str, order_id: str | None = None
) -> list[OutboundMessage]:
    """A fixed notice for a safety reason code.

    * ``UNKNOWN_SENDER``: enquiry-only reply; no orders or credit for unregistered numbers.
    * ``PAYMENT_CLAIM_UNVERIFIED``: "verify karke batayenge"; never treats the claim as paid.
    * ``INJECTION_SUSPECTED``: polite refusal; only the owner changes rates or approvals.
    * ``NO_APPROVAL_RECORD``: no record of the claimed approval; the owner is asked.
    * ``STALE_BUTTON``: the tap was on an old summary.
    * ``KILL_SWITCH_ON`` and ``BLOCKED_SENDER``: silence (an empty list).

    Raises ``ValueError`` for any other reason code.
    """
    if reason in _SILENT:
        return []
    kind = _NOTICE_KINDS.get(reason)
    if kind is None:
        raise ValueError(f"no notice template for {reason}")
    return [
        OutboundMessage(
            to=to,
            text=phrase(language, f"notice.{reason.value}"),
            language=language,
            kind=kind,
            order_id=order_id,
            reason_codes=[reason],
        )
    ]


def _readback(
    decision: Decision,
    language: Language,
    catalogue: Catalogue,
    to: str,
    mov_paise: int | None,
    signer: ButtonSigner | None,
) -> list[OutboundMessage]:
    order = decision.order
    header_key = (
        "readback.header_part_fill"
        if decision.action is OrderAction.PART_FILL
        else "readback.header"
    )
    body = [
        phrase(language, header_key, order_id=order.order_id),
        *order_rows(order, language=language, catalogue=catalogue),
        *out_of_stock_rows(order, language=language, catalogue=catalogue),
    ]
    total = format_inr(order.subtotal_paise)
    tail = [phrase(language, "readback.total", total=total)]
    if ReasonCode.BELOW_MOV in (*decision.reason_codes, *order.reason_codes):
        tail.append(
            phrase(language, "readback.mov", mov=format_inr(mov_paise), total=total)
            if mov_paise is not None
            else phrase(language, "readback.mov_no_amount")
        )
    tail.append(phrase(language, "readback.footer"))
    buttons = make_buttons(
        [
            ("confirm", phrase(language, "button.confirm")),
            ("change", phrase(language, "button.change")),
            ("cancel", phrase(language, "button.cancel")),
        ],
        order_id=order.order_id,
        version=order.version,
        signer=signer,
    )
    codes = list(decision.reason_codes)
    whole = "\n".join(body + tail)
    if len(whole) <= WHATSAPP_BODY_LIMIT:
        return [_message(to, whole, language, "readback", order, buttons, codes)]
    return [
        _message(to, "\n".join(body), language, "readback", order, reason_codes=codes),
        _message(to, "\n".join(tail), language, "readback", order, buttons, codes),
    ]


def _clarification(
    clarification: Clarification,
    decision: Decision,
    language: Language,
    catalogue: Catalogue,
    to: str,
    signer: ButtonSigner | None,
) -> OutboundMessage:
    order = decision.order
    line = next((x for x in order.lines if x.line_no == clarification.line_no), None)
    prefix = ""
    if line is not None and line.sku_id and clarification.kind != "sku":
        prefix = phrase(language, "clarify.prefix", name=catalogue.get(line.sku_id).name)
    text = prefix + _question(clarification, language, catalogue)
    line_no = clarification.line_no or 0
    buttons = make_buttons(
        [(f"clarify.{line_no}.{i}", option) for i, option in enumerate(clarification.options)],
        order_id=order.order_id,
        version=order.version,
        signer=signer,
    )
    return _message(
        to, text, language, "clarification", order, buttons, list(decision.reason_codes)
    )


def _question(clarification: Clarification, language: Language, catalogue: Catalogue) -> str:
    """The question text, quoting the phrase that was heard."""
    heard = clarification.heard_text.strip()
    options = [o for o in clarification.options if o.strip()]
    or_word = f" {phrase(language, 'word.or')} "
    match clarification.kind:
        case "sku" if options:
            names = _option_names(clarification, catalogue)
            listed = "\n".join(f"• {name}" for name in names)
            return phrase(language, "clarify.sku", heard=heard, options=listed)
        case "sku":
            return phrase(language, "clarify.sku_none", heard=heard)
        case "quantity" | "asr" if len(options) >= 2:
            quoted = [f"'{o}'" for o in options]
            return phrase(
                language, "clarify.choice", first=quoted[0], rest=or_word.join(quoted[1:])
            )
        case "quantity" | "asr":
            return phrase(language, "clarify.quantity_open", heard=heard)
        case "unit" if len(options) >= 2:
            return phrase(
                language,
                "clarify.unit",
                heard=heard,
                first=options[0],
                rest=or_word.join(options[1:]),
            )
        case "duplicate":
            return phrase(language, "clarify.duplicate")
        case _:
            return phrase(language, "clarify.other", heard=heard)


def _option_names(clarification: Clarification, catalogue: Catalogue) -> list[str]:
    """``Sku.name`` for each SKU option, or the option labels if the ids don't line up."""
    known = catalogue.by_id()
    values = clarification.option_values
    if values and len(values) == len(clarification.options) and all(v in known for v in values):
        return [known[v].name for v in values]
    return list(clarification.options)


def _hold_text(decision: Decision, language: Language, ledger: LedgerSummary | None) -> str:
    order = decision.order
    codes = {*decision.reason_codes, *order.reason_codes}
    if order.subtotal_paise > 0:
        header = phrase(
            language, "hold.header", order_id=order.order_id, total=format_inr(order.subtotal_paise)
        )
    else:  # nothing priced yet (lines still being clarified): don't show "₹0"
        header = phrase(language, "hold.header_no_total", order_id=order.order_id)
    parts = [header]
    if ReasonCode.OVERDUE_INVOICE in codes:
        if ledger is not None and ledger.overdue_paise > 0:
            parts.append(phrase(language, "hold.overdue", overdue=format_inr(ledger.overdue_paise)))
        else:
            parts.append(phrase(language, "hold.overdue_no_amount"))
    elif ReasonCode.CREDIT_LIMIT_EXCEEDED in codes:
        if ledger is not None and ledger.outstanding_paise > 0:
            outstanding = format_inr(ledger.outstanding_paise)
            parts.append(phrase(language, "hold.limit", outstanding=outstanding))
        else:
            parts.append(phrase(language, "hold.limit_no_amount"))
    else:
        parts.append(phrase(language, "hold.review"))
        return " ".join(parts)
    parts.append(phrase(language, "hold.footer"))
    return " ".join(parts)


def _conditions(conditions: list[str], language: Language) -> str:
    """Condition codes in words ("Delivery pe UPI se payment karenge"); unknown codes verbatim."""
    words = [
        phrase(language, f"condition.{c}")
        if has_phrase(language, f"condition.{c}")
        else c.replace("_", " ")
        for c in conditions
    ]
    return phrase(language, "condition.join").join(words)


def _message(
    to: str,
    text: str,
    language: Language,
    kind: str,
    order: Order,
    buttons: list[Button] | None = None,
    reason_codes: list[ReasonCode] | None = None,
) -> OutboundMessage:
    return OutboundMessage(
        to=to,
        text=text,
        language=language,
        kind=kind,
        buttons=buttons or [],
        order_id=order.order_id,
        order_version=order.version,
        reason_codes=reason_codes or [],
    )


__all__ = [
    "WHATSAPP_BODY_LIMIT",
    "render",
    "render_confirmation",
    "render_negotiation",
    "render_notice",
    "render_owner_card",
]
