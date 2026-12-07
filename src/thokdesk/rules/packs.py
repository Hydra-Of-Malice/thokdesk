"""Catalogue evidence for an underspecified pack, independent of matcher confidence."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from functools import lru_cache

from thokdesk.domain import CustomerHistory, OrderLineDraft, ReasonCode, Sku
from thokdesk.matching.cues import clean, name_text, parse_pack_amount, read_cues, word_key

_MIN_ORDERS = 3
_DOMINANT_SHARE = 0.8


def _words(text: str) -> frozenset[str]:
    # Keep numbers in product names (5 Star) and pack aliases (Maggi 12 pack).
    return frozenset(word_key(word) for word in text.split())


@lru_cache(maxsize=1024)
def _surfaces(
    brand: str, name: str, variant: str, aliases: tuple[str, ...]
) -> tuple[frozenset[str], ...]:
    texts = (brand, name, f"{brand} {variant}", *aliases)
    return tuple(_words(name_text(clean(text))) for text in texts)


def _product_family(sku: Sku) -> frozenset[str]:
    name = _words(name_text(clean(sku.name)))
    variant = _words(name_text(clean(sku.variant or "")))
    return name - variant


@dataclass(frozen=True)
class PackDecision:
    """SKU choices grounded in the catalogue, or one SKU identified by a pack cue or history."""

    options: tuple[Sku, ...]
    reason: ReasonCode


def pack_decision(
    draft: OrderLineDraft,
    skus: Collection[Sku],
    available: Mapping[str, int],
    history: CustomerHistory,
) -> PackDecision | None:
    """Return pack choices or a SKU identified by a written cue or the shop's history.

    A brand or product phrase must fit catalogue words and identify one brand.
    Explicit pack and price cues narrow that family before checking stock.
    """
    active = [sku for sku in skus if sku.active]
    prices = frozenset(sku.price_point_paise or sku.mrp_paise for sku in active)
    cues = read_cues(draft.product_text, draft.price_point_paise, price_points=prices)
    words = _words(cues.name)
    if not words:
        return None
    family = [
        sku
        for sku in active
        if any(
            words <= surface
            for surface in _surfaces(sku.brand, sku.name, sku.variant or "", sku.aliases)
        )
        and _fits_pack(sku, cues.pack_amount)
        and (
            cues.price_paise is None or (sku.price_point_paise or sku.mrp_paise) == cues.price_paise
        )
    ]
    # A named product alias can identify a family without specifying a pack. Keep all
    # packs of that product, but exclude other products that merely contain its words
    # (e.g. "Tata namak" names Tata Salt, while "Tata Salt Lite" names a different product).
    if not any(words <= _words(clean(sku.brand)) for sku in family):
        explicit = [
            sku for sku in family if any(cues.text == clean(alias) for alias in sku.aliases)
        ]
        if (
            len(family) > 1
            and len(explicit) == 1
            and (cues.price_paise is not None or cues.pack_amount is not None)
        ):
            return PackDecision(tuple(explicit), ReasonCode.MATCHED_PACK_CUE)
        named = {
            _product_family(sku)
            for sku in family
            if any(cues.name == name_text(clean(alias)) for alias in sku.aliases)
        }
        if named:
            family = [sku for sku in family if _product_family(sku) in named]
    in_stock = [sku for sku in family if available.get(sku.sku_id, 0) > 0]
    if len(in_stock) < 2 or len({sku.brand.casefold() for sku in in_stock}) > 1:
        return None
    if len({(clean(sku.pack_size), clean(sku.variant or sku.name)) for sku in in_stock}) < 2:
        return None
    ranked = sorted(in_stock, key=lambda sku: sku.sku_id)
    learned = {
        sku_id for phrase, sku_id in history.learned_aliases.items() if clean(phrase) == cues.text
    }
    if learned:
        taught = tuple(sku for sku in ranked if sku.sku_id in learned)
        if len(taught) == 1:
            return PackDecision(taught, ReasonCode.MATCHED_FROM_HISTORY)
        return PackDecision(taught or tuple(ranked), ReasonCode.PACK_SIZE_AMBIGUOUS)
    counts = {
        sku.sku_id: item.times_ordered if (item := history.items.get(sku.sku_id)) else 0
        for sku in family
    }
    total = sum(counts.values())
    for sku in ranked:
        count = counts[sku.sku_id]
        if count >= _MIN_ORDERS and count >= _DOMINANT_SHARE * total:
            return PackDecision((sku,), ReasonCode.MATCHED_FROM_HISTORY)
    return PackDecision(tuple(ranked), ReasonCode.PACK_SIZE_AMBIGUOUS)


def _fits_pack(sku: Sku, asked_amount: float | None) -> bool:
    if asked_amount is None:
        return True
    amount = parse_pack_amount(clean(sku.pack_size))
    return amount is not None and abs(asked_amount - amount) <= 0.01 * amount
