"""Read-only lookups over a ``PriceBook`` and ``Catalogue``, with unit conversion.

Prices can be stored per case and asked per piece or inner (and vice versa). Conversions go
through pieces and round half-up to the paisa. The floor conversion rounds up instead, so the
floor is never understated.
"""

from __future__ import annotations

from datetime import date

from thokdesk.domain import (
    Catalogue,
    CustomerPriceOverride,
    MinimumOrderQty,
    PriceBook,
    PriceList,
    QuantitySlab,
    Sku,
    SkuCost,
    UnitKind,
)
from thokdesk.pricing.errors import PricingError
from thokdesk.pricing.money import BASIS_POINTS, ceil_div, round_half_up_div


def unit_pieces(sku: Sku, unit: UnitKind) -> int:
    """Pieces in one ``unit`` of ``sku``; raises ``PricingError`` for uncountable units."""
    pieces = sku.pieces_per(unit)
    if pieces is None:
        raise PricingError(f"unit {unit.value!r} has no piece count for SKU {sku.sku_id!r}")
    return pieces


def convert_price(price_paise: int, from_pieces: int, to_pieces: int) -> int:
    """Re-express a per-unit price for a unit of a different size (half-up to the paisa)."""
    return round_half_up_div(price_paise * to_pieces, from_pieces)


class PriceBookIndex:
    """Indexed view of the price book. Holds the secret cost table; never expose it."""

    def __init__(self, price_book: PriceBook, catalogue: Catalogue) -> None:
        """Index price lists, overrides, MOQs and costs by id for constant-time lookups."""
        self._skus = catalogue.by_id()
        self._lists = {pl.price_list_id: pl for pl in price_book.price_lists}
        self._overrides: dict[tuple[str, str], list[CustomerPriceOverride]] = {}
        for override in price_book.overrides:
            key = (override.customer_id, override.sku_id)
            self._overrides.setdefault(key, []).append(override)
        self._moqs: dict[str, MinimumOrderQty] = {}
        for moq in price_book.moqs:
            self._moqs.setdefault(moq.sku_id, moq)
        self._costs: dict[str, SkuCost] = {}
        for cost in price_book.costs:
            self._costs.setdefault(cost.sku_id, cost)

    def __repr__(self) -> str:
        """Short repr that never prints costs."""
        return f"PriceBookIndex(skus={len(self._skus)}, price_lists={len(self._lists)})"

    def sku(self, sku_id: str) -> Sku:
        """The catalogue entry for ``sku_id``; raises ``PricingError`` if unknown."""
        try:
            return self._skus[sku_id]
        except KeyError:
            raise PricingError(f"unknown SKU {sku_id!r}") from None

    def price_list(self, price_list_id: str) -> PriceList:
        """The price list ``price_list_id``; raises ``PricingError`` if unknown."""
        try:
            return self._lists[price_list_id]
        except KeyError:
            raise PricingError(f"unknown price list {price_list_id!r}") from None

    def list_price(self, price_list: PriceList, sku: Sku, unit: UnitKind) -> int:
        """List price per ``unit``: an exact entry, else converted from another countable unit."""
        to_pieces = unit_pieces(sku, unit)
        converted: int | None = None
        for entry in price_list.entries:
            if entry.sku_id != sku.sku_id:
                continue
            if entry.unit == unit:
                return entry.price_paise
            from_pieces = sku.pieces_per(entry.unit)
            if converted is None and from_pieces is not None:
                converted = convert_price(entry.price_paise, from_pieces, to_pieces)
        if converted is None:
            raise PricingError(
                f"no list price for SKU {sku.sku_id!r} in price list {price_list.price_list_id!r}"
            )
        return converted

    def slabs(
        self, price_list: PriceList, sku: Sku, unit: UnitKind
    ) -> list[tuple[QuantitySlab, int, int]]:
        """Countable slabs as ``(slab, threshold_pieces, price_per_unit)``, by threshold."""
        to_pieces = unit_pieces(sku, unit)
        found: list[tuple[QuantitySlab, int, int]] = []
        for slab in price_list.slabs:
            slab_pieces = sku.pieces_per(slab.unit) if slab.sku_id == sku.sku_id else None
            if slab_pieces is None:
                continue
            price = convert_price(slab.price_paise, slab_pieces, to_pieces)
            found.append((slab, slab.min_qty * slab_pieces, price))
        return sorted(found, key=lambda item: (item[1], item[2]))

    def override_price(self, customer_id: str, sku: Sku, unit: UnitKind, today: date) -> int | None:
        """This customer's standing rate per ``unit`` if one is valid on ``today``, else ``None``.

        An exact-unit override wins over one that needs converting.
        """
        valid = [
            o
            for o in self._overrides.get((customer_id, sku.sku_id), [])
            if o.valid_until is None or o.valid_until >= today
        ]
        for override in valid:
            if override.unit == unit:
                return override.price_paise
        to_pieces = unit_pieces(sku, unit)
        for override in valid:
            from_pieces = sku.pieces_per(override.unit)
            if from_pieces is not None:
                return convert_price(override.price_paise, from_pieces, to_pieces)
        return None

    def below_moq(self, sku: Sku, qty_pieces: int) -> bool:
        """True if ``qty_pieces`` is below the SKU's minimum order quantity.

        A MOQ stated in an uncountable unit cannot be checked, so it counts as not met and the
        line stays at the standard rate.
        """
        moq = self._moqs.get(sku.sku_id)
        if moq is None:
            return False
        per_unit = sku.pieces_per(moq.unit)
        return per_unit is None or qty_pieces < moq.min_qty * per_unit

    def floor_paise(self, sku: Sku, unit: UnitKind) -> int | None:
        """SECRET. Landed cost x (1 + min margin) per ``unit``, rounded up; ``None`` if unknown."""
        cost = self._costs.get(sku.sku_id)
        if cost is None:
            return None
        from_pieces = sku.pieces_per(cost.unit)
        to_pieces = sku.pieces_per(unit)
        if from_pieces is None or to_pieces is None:
            return None
        numerator = cost.landed_cost_paise * to_pieces * (BASIS_POINTS + cost.min_margin_bp)
        return ceil_div(numerator, from_pieces * BASIS_POINTS)
