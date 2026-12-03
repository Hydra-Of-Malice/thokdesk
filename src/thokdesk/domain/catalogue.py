"""Catalogue, stock and customer-facing reference data.

Money is always integer paise (``₹1 = 100``). Quantities of physical goods are integer pieces
once resolved; trade units (case, inner, strip, dozen) convert through the SKU's pack sizes.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from thokdesk.domain.enums import UnitKind


class Sku(BaseModel):
    """One sellable item, e.g. "Parle-G 70 g, ₹5 pack"."""

    model_config = ConfigDict(frozen=True)

    sku_id: str
    name: str  # canonical English name shown on invoices
    brand: str
    category: str
    variant: str | None = None  # flavour / colour / type
    pack_size: str  # human label, e.g. "70 g", "1 L"
    mrp_paise: int  # legal ceiling per piece (Legal Metrology)
    price_point_paise: int | None = None  # retail price point, e.g. 500 for a "₹5 wala" pack
    pieces_per_case: int = Field(gt=0)  # one peti / carton
    pieces_per_inner: int | None = None  # one dabba / box, if the item has inner packs
    pieces_per_strip: int | None = None  # one ladi, for sachets
    hsn: str
    gst_bp: int  # GST rate in basis points (500 = 5%)
    aliases: tuple[str, ...] = ()  # Hinglish / Devanagari / shop-slang names
    active: bool = True

    def pieces_per(self, unit: UnitKind) -> int | None:
        """Pieces in one ``unit`` of this SKU, or ``None`` if the unit does not apply."""
        match unit:
            case UnitKind.PIECE:
                return 1
            case UnitKind.CASE:
                return self.pieces_per_case
            case UnitKind.INNER:
                return self.pieces_per_inner
            case UnitKind.STRIP:
                return self.pieces_per_strip
            case UnitKind.DOZEN:
                return 12
            case UnitKind.GROSS:
                return 144
            case _:
                return None  # weight/volume units need a pack-size conversion, not pieces


class Catalogue(BaseModel):
    skus: list[Sku]

    def by_id(self) -> dict[str, Sku]:
        return {s.sku_id: s for s in self.skus}

    def get(self, sku_id: str) -> Sku:
        for sku in self.skus:
            if sku.sku_id == sku_id:
                return sku
        raise KeyError(sku_id)


class StockLevel(BaseModel):
    sku_id: str
    on_hand_pieces: int
    reserved_pieces: int = 0

    @property
    def available_pieces(self) -> int:
        return max(0, self.on_hand_pieces - self.reserved_pieces)
