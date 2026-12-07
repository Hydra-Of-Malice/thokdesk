"""Catalogue evidence for an underspecified pack, independent of matcher confidence."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from functools import lru_cache

from thokdesk.domain import CustomerHistory, OrderLineDraft, Sku
from thokdesk.matching.cues import clean, name_text, parse_pack_amount, read_cues, word_key

_MIN_ORDERS = 3
_DOMINANT_SHARE = 0.8


def _words(text: str) -> frozenset[str]:
    # Keep numbers in product names (5 Star) and pack aliases (Maggi 12 pack).
    return frozenset(word_key(word) for word in text.split())


@lru_cache(maxsize=1024)
def _surfaces(
    brand: str, name: str, variant: str, aliases: tuple[str, ...]
) -> tuple[frozenset, ...]:
    texts = (brand, name, f"{brand} {variant}", *aliases)
    return tuple(_words(name_text(clean(text))) for text in texts)


def pack_choices(
    draft: OrderLineDraft,
    skus: Collection[Sku],
    available: Mapping[str, int],
    history: CustomerHistory,
) -> tuple[Sku, ...]:
    """Return the pack options, one history-backed choice, or no pack decision.

    A brand or product phrase must fit catalogue words and identify one brand.
    Explicit pack and price cues narrow that family before checking stock.
    """
    active = [sku for sku in skus if sku.active]
    prices = frozenset(sku.price_point_paise or sku.mrp_paise for sku in active)
    cues = read_cues(draft.product_text, draft.price_point_paise, price_points=prices)
    words = _words(cues.name)
    if not words:
        return ()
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
        named = {
            name_text(clean(sku.name))
            for sku in family
            if any(cues.name == name_text(clean(alias)) for alias in sku.aliases)
        }
        if named:
            family = [sku for sku in family if name_text(clean(sku.name)) in named]
    in_stock = [sku for sku in family if available.get(sku.sku_id, 0) > 0]
    if len(in_stock) < 2 or len({sku.brand.casefold() for sku in in_stock}) > 1:
        return ()
    if len({(clean(sku.pack_size), clean(sku.variant or sku.name)) for sku in in_stock}) < 2:
        return ()
    ranked = sorted(in_stock, key=lambda sku: sku.sku_id)
    learned = {
        sku_id for phrase, sku_id in history.learned_aliases.items() if clean(phrase) == cues.text
    }
    if learned:
        return tuple(sku for sku in ranked if sku.sku_id in learned) or tuple(ranked)
    counts = {
        sku.sku_id: item.times_ordered if (item := history.items.get(sku.sku_id)) else 0
        for sku in family
    }
    total = sum(counts.values())
    for sku in ranked:
        count = counts[sku.sku_id]
        if count >= _MIN_ORDERS and count >= _DOMINANT_SHARE * total:
            return (sku,)
    return tuple(ranked)


def _fits_pack(sku: Sku, asked_amount: float | None) -> bool:
    if asked_amount is None:
        return True
    amount = parse_pack_amount(clean(sku.pack_size))
    return amount is not None and abs(asked_amount - amount) <= 0.01 * amount
