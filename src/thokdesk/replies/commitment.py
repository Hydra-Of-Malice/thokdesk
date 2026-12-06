"""Deterministic commitment checker: every figure, product and promise in a reply must be traceable.

Guard models classify unsafe *content*; they do not notice a reply promising a ₹ figure nobody
approved (the Chevrolet "$1 Tahoe" failure). This checker does. For one outbound message it:

1. canonicalises the text and button titles (``replies.figures.canonical``);
2. records every catalogue product named (``Sku.name``);
3. masks text that is allowed to carry figures: full product names (with the pack sizes and
   price points inside them, "5.5 ml (₹1 pack)"), allowed phrases (the buyer's own words) and the
   order id. Every one is matched against the same unmasked text and all matches are blanked
   together, so overlapping spans cannot cut each other apart: a buyer who typed part of a name
   ("clinic plus") cannot leave the rest of that name's figures exposed, and a product name
   cannot cut a longer allowed phrase around it (an owner-card explanation line);
4. flags
   * ``secret_leak``: a secret pricing term (cost, margin, floor, लागत ...);
   * ``unapproved_promise``: a promise phrase whose category has no approval record;
   * ``unapproved_sku``: a product that is not in the order, a verified offer or the allowances;
   * ``unapproved_amount``: a ₹ amount (or any percentage) not traceable to the order, a
     verified offer or the allowances;
   * ``unapproved_quantity``: a plain number (or a Hindi number word next to a unit) not
     traceable the same way.

Approval records: a verified offer approves discount wording; an order in ``APPROVED`` status
approves "pakka" / "confirmed"; any other category needs ``Allowances.approvals``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal

from thokdesk.domain import (
    Catalogue,
    CommitmentViolation,
    Offer,
    Order,
    OrderStatus,
    OutboundMessage,
)
from thokdesk.replies.allowances import Allowances
from thokdesk.replies.figures import (
    AMOUNT,
    PERCENT,
    Figure,
    canonical,
    extract_figures,
    word_figures,
)
from thokdesk.replies.formatting import clock_numbers
from thokdesk.replies.promises import (
    CONFIRMATION,
    DEFAULT_SECRET_TERMS,
    DELIVERY_RECORDED,
    DISCOUNT,
    DISPATCH,
    find_promises,
    secret_term_pattern,
)
from thokdesk.replies.tone import find_rude

OfferVerifier = Callable[[Offer], bool]
_MASK = " ¤ "


def message_surface(message: OutboundMessage) -> str:
    """Everything the recipient will read: the text plus every button title."""
    return "\n".join([message.text, *(button.title for button in message.buttons)])


class CommitmentChecker:
    """Checks outbound messages for figures, products and promises nobody approved.

    ``verify_offer`` is the pricing engine's signature check (``PriceEngine.verify_offer``).
    Without it no offer is trusted, so offer prices are refused (fail closed). An offer is also
    refused when it belongs to a different customer than the order.
    """

    def __init__(
        self,
        catalogue: Catalogue,
        *,
        secret_terms: Sequence[str] = DEFAULT_SECRET_TERMS,
        verify_offer: OfferVerifier | None = None,
    ) -> None:
        self._secret_re = secret_term_pattern(tuple(secret_terms))
        self._verify_offer = verify_offer
        names = sorted(
            ((sku.sku_id, canonical(sku.name)) for sku in catalogue.skus if sku.name.strip()),
            key=lambda pair: -len(pair[1]),
        )
        self._sku_patterns = [(sku_id, _bounded(name)) for sku_id, name in names]

    def check(
        self,
        message: OutboundMessage,
        *,
        order: Order | None,
        offers: list[Offer],
        allowances: Allowances | None = None,
    ) -> list[CommitmentViolation]:
        """All violations in ``message``; an empty list means it may be released."""
        allow = allowances or Allowances()
        ids = {i for i in (message.order_id, order.order_id if order else None) if i}
        numeric_ids = frozenset(Decimal(i) for i in ids if i.isdigit())
        allow = allow.merged(Allowances(numbers=numeric_ids))
        trusted = self.verified_offers(offers, order=order)
        text = canonical(message_surface(message))
        named_skus = self._named_skus(text)
        allowed_spans = [
            *(pattern for _, pattern in self._sku_patterns),
            *_phrase_patterns([*_phrases(order, allow), *ids]),
        ]
        text = _mask(text, allowed_spans)
        violations = [
            *self._secret_violations(text),
            *_tone_violations(text),
            *_promise_violations(text, order, trusted, allow),
            *_sku_violations(named_skus, order, trusted, allow),
            *_figure_violations(text, order, trusted, allow),
        ]
        return _dedupe(violations)

    def verified_offers(self, offers: Iterable[Offer], *, order: Order | None) -> list[Offer]:
        """The offers whose signature verifies and that belong to the order's customer."""
        if self._verify_offer is None:
            return []
        return [
            offer
            for offer in offers
            if (order is None or offer.customer_id == order.customer_id)
            and self._verify_offer(offer)
        ]

    def _named_skus(self, text: str) -> set[str]:
        """Every SKU whose ``Sku.name`` appears in ``text``.

        Names are taken longest first and blanked once counted, so "Parle-G 70 g Gold" is not
        also read as "Parle-G 70 g".
        """
        named: set[str] = set()
        for sku_id, pattern in self._sku_patterns:
            text, count = pattern.subn(_MASK, text)
            if count:
                named.add(sku_id)
        return named

    def _secret_violations(self, text: str) -> list[CommitmentViolation]:
        return [
            CommitmentViolation(
                kind="secret_leak",
                text=match.group(0),
                detail="internal pricing term; never shown to buyers",
            )
            for match in self._secret_re.finditer(text)
        ]


def _tone_violations(text: str) -> list[CommitmentViolation]:
    """Rude or insulting wording (``replies.tone``); the guard model does not cover it."""
    return [
        CommitmentViolation(
            kind="rude_tone",
            text=fragment,
            detail="rude or insulting wording; never sent to a shop",
        )
        for fragment in find_rude(text)
    ]


def _promise_violations(
    text: str, order: Order | None, trusted: list[Offer], allow: Allowances
) -> list[CommitmentViolation]:
    approved = set(allow.approvals)
    if trusted:
        approved.add(DISCOUNT)
    if order is not None and order.status is OrderStatus.APPROVED:
        approved.add(CONFIRMATION)
    if order is not None and order.status is OrderStatus.DISPATCHED:
        approved.add(DISPATCH)
    if order is not None and order.status is OrderStatus.DELIVERED:
        approved.add(DELIVERY_RECORDED)
    return [
        CommitmentViolation(
            kind="unapproved_promise",
            text=fragment,
            detail=f"'{category}' promise without an approval record",
        )
        for category, fragment in find_promises(text)
        if category not in approved
    ]


def _sku_violations(
    named: set[str], order: Order | None, trusted: list[Offer], allow: Allowances
) -> list[CommitmentViolation]:
    allowed = set(allow.sku_ids) | {offer.sku_id for offer in trusted}
    if order is not None:
        allowed |= {line.sku_id for line in order.lines if line.sku_id}
        allowed |= {line.quote.sku_id for line in order.lines if line.quote}
    return [
        CommitmentViolation(
            kind="unapproved_sku",
            text=sku_id,
            detail="product is not in this order, a verified offer or the allowed options",
        )
        for sku_id in sorted(named - allowed)
    ]


def _figure_violations(
    text: str, order: Order | None, trusted: list[Offer], allow: Allowances
) -> list[CommitmentViolation]:
    amounts, numbers = _allowed_figures(order, trusted, allow)
    plain = numbers | {Decimal(paise) / 100 for paise in amounts}
    violations = []
    for figure in extract_figures(text) + word_figures(text):
        violation = _judge(figure, amounts, plain)
        if violation is not None:
            violations.append(violation)
    return violations


def _judge(figure: Figure, amounts: set[int], plain: set[Decimal]) -> CommitmentViolation | None:
    if figure.kind == PERCENT:
        return CommitmentViolation(
            kind="unapproved_amount", text=figure.text, detail="percentages are never quoted"
        )
    if figure.kind == AMOUNT:
        if figure.paise in amounts:
            return None
        return CommitmentViolation(
            kind="unapproved_amount",
            text=figure.text,
            detail="₹ amount not in the order, a verified offer or the allowed amounts",
        )
    if figure.value in plain:
        return None
    return CommitmentViolation(
        kind="unapproved_quantity",
        text=figure.text,
        detail="number not in the order, a verified offer or the allowed numbers",
    )


def _allowed_figures(
    order: Order | None, trusted: list[Offer], allow: Allowances
) -> tuple[set[int], set[Decimal]]:
    amounts = set(allow.amounts_paise)
    numbers = set(allow.numbers)
    if order is not None:
        amounts.add(order.subtotal_paise)
        for line in order.lines:
            numbers.add(Decimal(line.line_no))
            numbers.update(
                Decimal(v)
                for v in (line.qty_in_unit, line.qty_pieces, line.filled_pieces)
                if v is not None
            )
            if line.quote is not None:
                amounts.update({line.quote.unit_price_paise, line.quote.line_total_paise})
                numbers.add(Decimal(line.quote.qty))
    for offer in trusted:
        amounts.add(offer.unit_price_paise)
        numbers.add(Decimal(offer.min_qty))
        numbers.update(clock_numbers(offer.valid_until))
    return amounts, numbers


def _phrases(order: Order | None, allow: Allowances) -> list[str]:
    """Phrases that may carry figures: allowances plus the buyer's product and quantity text."""
    phrases = list(allow.phrases)
    if order is not None:
        for line in order.lines:
            phrases.append(line.draft.product_text)
            if line.draft.quantity_text:
                phrases.append(line.draft.quantity_text)
    return phrases


def _phrase_patterns(phrases: Iterable[str]) -> list[re.Pattern[str]]:
    """Whole-span patterns for allowed phrases. A phrase without a letter gets no pattern, so a
    bare number such as "100" can never hide a figure."""
    keys = {canonical(p).strip() for p in phrases}
    return [_bounded(key) for key in sorted(keys) if any(ch.isalpha() for ch in key)]


def _mask(text: str, patterns: Iterable[re.Pattern[str]]) -> str:
    """Blank out every match of every pattern, all found in the same unmasked ``text``.

    Masking one pattern before matching the next would let a short span cut a longer one apart
    (the buyer's "clinic plus" inside "Clinic Plus ... 5.5 ml (₹1 pack)"), leaving the rest of the
    longer span's figures exposed. Matching everything first and then blanking the union of the
    matches makes the result independent of pattern order. Overlapping or touching matches merge
    into one blank.
    """
    spans = sorted(match.span() for pattern in patterns for match in pattern.finditer(text))
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    pieces: list[str] = []
    cursor = 0
    for start, end in merged:
        pieces += [text[cursor:start], _MASK]
        cursor = end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _bounded(phrase: str) -> re.Pattern[str]:
    """Match ``phrase`` only as a whole span: not inside a word, a number or after ``₹``."""
    return re.compile(rf"(?<![\w₹]){re.escape(phrase)}(?![\w])")


def _dedupe(violations: list[CommitmentViolation]) -> list[CommitmentViolation]:
    seen: set[tuple[str, str]] = set()
    unique = []
    for violation in violations:
        key = (violation.kind, violation.text)
        if key not in seen:
            seen.add(key)
            unique.append(violation)
    return unique
