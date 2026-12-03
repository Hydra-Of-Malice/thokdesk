"""Compact, hand-written specification types for the synthetic catalogue.

A ``SkuSpec`` is the human-authored description of one product. ``build_catalogue`` turns the
specs into domain ``Sku`` objects. Prices, costs and stock are derived later by the generator, so
the specs only hold facts a distributor would print on a rate card: brand, line, pack, MRP, pack
hierarchy and shop slang.

SKU ids follow ``<CAT>-<FAMILY...>-<SIZE>``. Everything before the last ``-`` is the *family*
(the same product in different sizes or price points), which the eval sets use to build
deliberately ambiguous mentions.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class CategorySpec:
    """Defaults shared by every SKU in a category.

    Margins are in basis points. ``retailer_margin_bp`` sets the price to retailer (PTR) below
    MRP; ``distributor_margin_bp`` sets the secret landed cost below the standard case price.
    """

    key: str
    hsn: str
    gst_bp: int
    retailer_margin_bp: int
    distributor_margin_bp: int


@dataclass(frozen=True)
class SkuSpec:
    """One product as a distributor's rate card would describe it."""

    sku_id: str
    brand: str
    line: str  # product line without pack, e.g. "Parle-G Glucose Biscuits"
    pack_size: str
    mrp: str  # rupees, as a decimal string
    case: int
    inner: int | None = None
    strip: int | None = None
    aliases: tuple[str, ...] = ()
    variant: str | None = None
    price_point: bool = False  # sold and named by its price, e.g. "5 wala"
    hsn: str | None = None  # overrides the category HSN
    gst_bp: int | None = None  # overrides the category GST rate

    @property
    def mrp_paise(self) -> int:
        """MRP per piece in integer paise."""
        return int(Decimal(self.mrp) * 100)

    @property
    def display_name(self) -> str:
        """Canonical English invoice name, e.g. ``Parle-G Glucose Biscuits 65 g (₹5 pack)``."""
        parts = [self.line]
        if self.variant:
            parts.append(self.variant)
        parts.append(self.pack_size)
        name = " ".join(parts)
        if self.price_point:
            name += f" (₹{self.mrp} pack)"
        return name


def family_id(sku_id: str) -> str:
    """The product family of ``sku_id``: everything before the last ``-`` (drops the size)."""
    return sku_id.rsplit("-", 1)[0]
