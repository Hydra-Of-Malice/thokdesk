"""Canonical serialisation and HMAC-SHA256 signing of ``Offer`` records.

The signing key is derived from the offer secret and a digest of the price version (price lists
plus catalogue MRPs and pack sizes). A price-list or MRP revision therefore invalidates every
outstanding offer, and the buyer gets a fresh quote. Customer overrides and the cost table are
not part of the version, so adding a standing rate for one shop does not void other offers.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime

from thokdesk.domain import Catalogue, Offer, PriceBook

OFFER_ISSUERS = frozenset({"engine", "owner"})
_DOMAIN = b"thokdesk.offer.v1"


def as_utc(moment: datetime) -> datetime:
    """``moment`` in UTC. Naive datetimes are taken to be UTC already."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def _canonical_json(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def price_version_digest(price_book: PriceBook, catalogue: Catalogue) -> bytes:
    """SHA-256 over the price lists and each SKU's MRP and pack sizes."""
    payload = {
        "price_lists": [
            pl.model_dump(mode="json")
            for pl in sorted(price_book.price_lists, key=lambda pl: pl.price_list_id)
        ],
        "skus": [
            {
                "sku_id": sku.sku_id,
                "mrp_paise": sku.mrp_paise,
                "pieces_per_case": sku.pieces_per_case,
                "pieces_per_inner": sku.pieces_per_inner,
                "pieces_per_strip": sku.pieces_per_strip,
            }
            for sku in sorted(catalogue.skus, key=lambda s: s.sku_id)
        ],
    }
    return hashlib.sha256(_canonical_json(payload)).digest()


def derive_signing_key(secret: bytes, price_book: PriceBook, catalogue: Catalogue) -> bytes:
    """Per-price-version signing key: HMAC(secret, domain || price version digest)."""
    message = _DOMAIN + b"|key|" + price_version_digest(price_book, catalogue)
    return hmac.new(secret, message, hashlib.sha256).digest()


def canonical_bytes(offer: Offer) -> bytes:
    """Stable byte form of every offer field except ``signature``.

    Keys are sorted, separators fixed, ``valid_until`` normalised to UTC ISO-8601, and the
    ``conditions`` order is kept as issued.
    """
    payload = {
        "offer_id": offer.offer_id,
        "customer_id": offer.customer_id,
        "sku_id": offer.sku_id,
        "unit": offer.unit.value,
        "min_qty": offer.min_qty,
        "unit_price_paise": offer.unit_price_paise,
        "valid_until": as_utc(offer.valid_until).isoformat(),
        "conditions": list(offer.conditions),
        "issued_by": offer.issued_by,
    }
    return _DOMAIN + b"|offer|" + _canonical_json(payload)


def compute_signature(offer: Offer, key: bytes) -> str:
    """Hex HMAC-SHA256 of the offer's canonical bytes."""
    return hmac.new(key, canonical_bytes(offer), hashlib.sha256).hexdigest()


def signature_matches(offer: Offer, key: bytes) -> bool:
    """Constant-time check of ``offer.signature``; any malformed signature is simply False."""
    expected = compute_signature(offer, key).encode("ascii")
    return hmac.compare_digest(expected, offer.signature.encode("utf-8"))


def new_offer_id() -> str:
    """A random, unguessable offer id such as ``off_3f9a1c0e5b7d2a64``."""
    return f"off_{secrets.token_hex(8)}"
