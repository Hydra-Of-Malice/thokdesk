"""Offer canonical form, HMAC signing, tamper detection, expiry and price-version binding."""

from __future__ import annotations

from datetime import UTC, timedelta

import pytest

from tests.pricing.synthetic import (
    GUPTA,
    SECRET,
    FakeClock,
    make_ask,
    make_catalogue,
    make_price_book,
)
from thokdesk.domain import CustomerPriceOverride, Offer, UnitKind
from thokdesk.pricing import PriceEngine
from thokdesk.pricing.offers import canonical_bytes, new_offer_id


@pytest.fixture
def offer(engine: PriceEngine, sharma) -> Offer:
    """An engine counter at the agent price, with a condition."""
    counter = engine.evaluate_ask(make_ask(12600), sharma).counter_offer
    assert counter is not None
    return counter


def test_canonical_bytes_ignore_the_signature(offer: Offer) -> None:
    assert canonical_bytes(offer) == canonical_bytes(offer.model_copy(update={"signature": ""}))


def test_canonical_bytes_treat_naive_datetimes_as_utc(offer: Offer) -> None:
    naive = offer.model_copy(update={"valid_until": offer.valid_until.replace(tzinfo=None)})
    assert canonical_bytes(naive) == canonical_bytes(offer)


def test_offer_survives_a_json_round_trip(engine: PriceEngine, offer: Offer) -> None:
    restored = Offer.model_validate_json(offer.model_dump_json())
    assert engine.verify_offer(restored)


@pytest.mark.parametrize(
    "change",
    [
        {"unit_price_paise": 12500},
        {"min_qty": 10},
        {"customer_id": GUPTA},
        {"sku_id": "DEMO-SOAP-75G"},
        {"unit": UnitKind.PIECE},
        {"conditions": []},
        {"conditions": ["upi_on_delivery", "free_delivery"]},
        {"issued_by": "owner"},
        {"offer_id": "off_0000000000000000"},
    ],
)
def test_tampered_fields_fail_verification(engine: PriceEngine, offer: Offer, change) -> None:
    assert not engine.verify_offer(offer.model_copy(update=change))


def test_extended_validity_fails_verification(engine: PriceEngine, offer: Offer) -> None:
    later = offer.model_copy(update={"valid_until": offer.valid_until + timedelta(days=7)})
    assert not engine.verify_offer(later)


@pytest.mark.parametrize(
    "mangle",
    [
        lambda s: s[:-1] + ("0" if s[-1] != "0" else "1"),
        lambda s: s.upper(),
        lambda s: "",
        lambda s: s + "00",
        lambda s: "₹" * 64,
    ],
)
def test_tampered_signatures_fail_without_raising(
    engine: PriceEngine, offer: Offer, mangle
) -> None:
    assert not engine.verify_offer(offer.model_copy(update={"signature": mangle(offer.signature)}))


def test_unsigned_offer_fails(engine: PriceEngine, offer: Offer) -> None:
    assert not engine.verify_offer(offer.model_copy(update={"signature": ""}))


def test_other_secret_cannot_verify(clock: FakeClock, offer: Offer) -> None:
    other = PriceEngine(
        make_price_book(), make_catalogue(), offer_secret=b"another-secret", now=clock
    )
    assert not other.verify_offer(offer)


def test_unknown_issuer_fails_even_with_a_valid_mac(engine: PriceEngine, offer: Offer) -> None:
    rogue = offer.model_copy(update={"issued_by": "llm"})
    assert not engine.verify_offer(rogue.model_copy(update={"signature": offer.signature}))


def test_offer_expires_at_valid_until(clock: FakeClock, engine: PriceEngine, offer: Offer) -> None:
    clock.current = offer.valid_until.astimezone(UTC) - timedelta(seconds=1)
    assert engine.verify_offer(offer) and not engine.is_expired(offer)
    clock.advance(seconds=1)
    assert engine.is_expired(offer)
    assert not engine.verify_offer(offer)


def test_same_price_version_verifies_in_a_new_engine(clock: FakeClock, offer: Offer) -> None:
    fresh = PriceEngine(make_price_book(), make_catalogue(), offer_secret=SECRET, now=clock)
    assert fresh.verify_offer(offer)


@pytest.mark.parametrize(
    ("book", "catalogue"),
    [
        (make_price_book(biscuit_list=13100), make_catalogue()),  # price-list revision
        (make_price_book(), make_catalogue(biscuit_mrp=1250)),  # MRP revision
    ],
)
def test_price_version_change_voids_open_offers(
    clock: FakeClock, offer: Offer, book, catalogue
) -> None:
    revised = PriceEngine(book, catalogue, offer_secret=SECRET, now=clock)
    assert not revised.verify_offer(offer)


def test_cost_and_override_changes_keep_offers_valid(clock: FakeClock, offer: Offer) -> None:
    override = CustomerPriceOverride(
        customer_id=GUPTA, sku_id="DEMO-SOAP-75G", unit=UnitKind.CASE, price_paise=148000
    )
    book = make_price_book(biscuit_landed=12100, extra_overrides=[override])
    assert PriceEngine(book, make_catalogue(), offer_secret=SECRET, now=clock).verify_offer(offer)


def test_offer_ids_are_random_and_prefixed() -> None:
    ids = {new_offer_id() for _ in range(200)}
    assert len(ids) == 200
    assert all(i.startswith("off_") and len(i) == 20 for i in ids)


def test_engine_requires_a_secret() -> None:
    with pytest.raises(ValueError):
        PriceEngine(make_price_book(), make_catalogue(), offer_secret=b"")
