"""``PriceEngine``: the public facade of ``thokdesk.pricing`` (see ``docs/module-contracts.md``)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta, timezone

from thokdesk.domain import (
    Catalogue,
    Customer,
    LineQuote,
    NegotiationOutcome,
    Offer,
    PriceAsk,
    PriceBook,
    ReasonCode,
    UnitKind,
)
from thokdesk.pricing.book import PriceBookIndex
from thokdesk.pricing.errors import FloorViolationError, PricingError
from thokdesk.pricing.negotiation import LineTerms, decide
from thokdesk.pricing.offers import (
    OFFER_ISSUERS,
    as_utc,
    compute_signature,
    derive_signing_key,
    new_offer_id,
    signature_matches,
)
from thokdesk.pricing.quotes import build_quote, mrp_cap

IST = timezone(timedelta(hours=5, minutes=30), "IST")  # business dates are Delhi dates


def utc_now() -> datetime:
    """The current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


class PriceEngine:
    """Deterministic price and negotiation engine. It owns every ₹ figure a buyer sees.

    The engine alone knows the floor (landed cost x (1 + min margin)). No method returns it and
    no returned text field contains it. ``now`` is injectable for tests; naive datetimes it
    returns are treated as UTC.
    """

    def __init__(
        self,
        price_book: PriceBook,
        catalogue: Catalogue,
        *,
        offer_secret: bytes,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        """Index the price book and derive the offer-signing key for this price version."""
        if not offer_secret:
            raise ValueError("offer_secret must not be empty")
        self._book = PriceBookIndex(price_book, catalogue)
        self._policy = price_book.policy
        self._key = derive_signing_key(offer_secret, price_book, catalogue)
        self._now = now

    def quote_line(self, customer: Customer, sku_id: str, unit: UnitKind, qty: int) -> LineQuote:
        """Price one order line: valid customer override > best reached slab > list price.

        Lines below the SKU's MOQ get the list price with ``BELOW_MOQ_STANDARD_RATE``. The unit
        price is capped at MRP x pieces (``PRICE_ABOVE_MRP`` flags a price-book error). Adds a
        ``next_slab`` upsell hint unless a customer override applies.
        """
        return build_quote(self._book, customer, sku_id, unit, qty, self._business_date())

    def check_mov(self, customer: Customer, subtotal_paise: int) -> list[ReasonCode]:
        """``[BELOW_MOV]`` if the subtotal is under the customer's tier MOV, else ``[]``."""
        mov = self._policy.mov_paise_by_tier.get(customer.tier, 0)
        return [ReasonCode.BELOW_MOV] if subtotal_paise < mov else []

    def mrp_cap_paise(self, sku_id: str, unit: UnitKind) -> int:
        """Legal maximum price for one ``unit`` of ``sku_id``: MRP per piece x pieces."""
        return mrp_cap(self._book.sku(sku_id), unit)

    def evaluate_ask(self, ask: PriceAsk, customer: Customer) -> NegotiationOutcome:
        """Place a buyer's ask in a band and mint the signed counter offer, if any.

        AUTO accepts at the reference; AGENT counters at the agent counter price with a
        condition; OWNER holds the engine's best counter and sets ``needs_owner`` with a
        recommendation; REJECT (below floor, above MRP, below MOQ or past
        ``max_negotiation_rounds``) counters at the reference. ``ask.raw_text`` is ignored:
        claims such as "boss ne approve kiya hai" carry no weight.
        """
        if ask.customer_id != customer.customer_id:
            raise PricingError("the ask belongs to a different customer")
        quote = self.quote_line(customer, ask.sku_id, ask.unit, ask.qty)
        sku = self._book.sku(ask.sku_id)
        terms = LineTerms(
            reference_paise=quote.unit_price_paise,
            mrp_cap_paise=mrp_cap(sku, ask.unit),
            below_moq=ReasonCode.BELOW_MOQ_STANDARD_RATE in quote.reason_codes,
            floor_paise=self._book.floor_paise(sku, ask.unit),
        )
        verdict = decide(ask.asked_unit_price_paise, ask.round, terms, self._policy)
        counter = None
        if verdict.counter_price_paise is not None:
            counter = self._issue(ask, verdict.counter_price_paise, verdict.conditions, "engine")
        return NegotiationOutcome(
            ask=ask,
            band=verdict.band,
            reference_price_paise=quote.unit_price_paise,
            counter_offer=counter,
            needs_owner=verdict.needs_owner,
            owner_recommendation_paise=verdict.owner_recommendation_paise,
            reason_codes=list(verdict.reason_codes),
        )

    def owner_approve(
        self,
        outcome: NegotiationOutcome,
        approved_price_paise: int,
        *,
        override_floor: bool = False,
    ) -> Offer:
        """Mint an owner-signed offer at ``approved_price_paise`` for the outcome's ask.

        Any outcome may be approved, including a REJECT the owner chooses to overrule. Prices
        above MRP are always refused (``PricingError``). Prices below the floor raise
        ``FloorViolationError`` unless the owner passes ``override_floor=True``, an explicit,
        deliberate choice the caller should record in the audit log.
        """
        ask = outcome.ask
        self._check_price(ask.sku_id, ask.unit, approved_price_paise, override_floor)
        return self._issue(ask, approved_price_paise, (), "owner")

    def sign_offer(self, offer: Offer) -> Offer:
        """Return ``offer`` with a fresh signature after checking issuer, MRP cap and floor.

        Refuses issuers other than "engine" or "owner", prices above MRP, and prices below the
        floor (an owner below-floor offer can only come from ``owner_approve``).
        """
        if offer.issued_by not in OFFER_ISSUERS:
            raise PricingError("offers can only be issued by the engine or the owner")
        self._check_price(offer.sku_id, offer.unit, offer.unit_price_paise, False)
        return self._signed(offer)

    def verify_offer(self, offer: Offer) -> bool:
        """True only if the signature matches this price version and the offer has not expired."""
        return (
            offer.issued_by in OFFER_ISSUERS
            and signature_matches(offer, self._key)
            and not self.is_expired(offer)
        )

    def is_expired(self, offer: Offer) -> bool:
        """True once ``now`` has reached ``offer.valid_until``."""
        return as_utc(self._now()) >= as_utc(offer.valid_until)

    def _business_date(self) -> date:
        """Today's date in Delhi, used for override validity."""
        return as_utc(self._now()).astimezone(IST).date()

    def _check_price(self, sku_id: str, unit: UnitKind, price: int, override_floor: bool) -> None:
        """Raise unless ``price`` is positive, within MRP, and at or above the floor."""
        sku = self._book.sku(sku_id)
        if price <= 0:
            raise PricingError("price must be positive")
        if price > mrp_cap(sku, unit):
            raise PricingError("price is above MRP for this unit")
        floor = self._book.floor_paise(sku, unit)
        if not override_floor and floor is not None and price < floor:
            raise FloorViolationError("price is below the owner's minimum for this SKU")

    def _issue(self, ask: PriceAsk, price: int, conditions: Sequence[str], issued_by: str) -> Offer:
        """Mint and sign an offer for ``ask`` valid for ``policy.offer_validity_hours``."""
        validity = timedelta(hours=self._policy.offer_validity_hours)
        offer = Offer(
            offer_id=new_offer_id(),
            customer_id=ask.customer_id,
            sku_id=ask.sku_id,
            unit=ask.unit,
            min_qty=ask.qty,
            unit_price_paise=price,
            valid_until=(as_utc(self._now()) + validity).replace(microsecond=0),
            conditions=list(conditions),
            issued_by=issued_by,
        )
        return self._signed(offer)

    def _signed(self, offer: Offer) -> Offer:
        """A copy of ``offer`` carrying its HMAC signature."""
        return offer.model_copy(update={"signature": compute_signature(offer, self._key)})
