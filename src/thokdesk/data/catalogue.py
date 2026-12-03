"""Turn the hand-written SKU specs into the domain ``Catalogue``."""

from __future__ import annotations

from thokdesk.data.catalogue_food import FOOD_CATALOGUE
from thokdesk.data.catalogue_grocery import GROCERY_CATALOGUE
from thokdesk.data.catalogue_home import HOME_CATALOGUE
from thokdesk.data.spec import CategorySpec, SkuSpec
from thokdesk.domain import Catalogue, Sku

ALL_SECTIONS: tuple[tuple[CategorySpec, tuple[SkuSpec, ...]], ...] = (
    *FOOD_CATALOGUE,
    *GROCERY_CATALOGUE,
    *HOME_CATALOGUE,
)


def sku_specs() -> list[tuple[CategorySpec, SkuSpec]]:
    """Every SKU spec paired with its category, in catalogue order."""
    return [(category, spec) for category, specs in ALL_SECTIONS for spec in specs]


def to_sku(category: CategorySpec, spec: SkuSpec) -> Sku:
    """Build one domain ``Sku`` from its spec and category defaults."""
    mrp = spec.mrp_paise
    return Sku(
        sku_id=spec.sku_id,
        name=spec.display_name,
        brand=spec.brand,
        category=category.key,
        variant=spec.variant,
        pack_size=spec.pack_size,
        mrp_paise=mrp,
        price_point_paise=mrp if spec.price_point else None,
        pieces_per_case=spec.case,
        pieces_per_inner=spec.inner,
        pieces_per_strip=spec.strip,
        hsn=spec.hsn or category.hsn,
        gst_bp=category.gst_bp if spec.gst_bp is None else spec.gst_bp,
        aliases=spec.aliases,
    )


def build_catalogue() -> Catalogue:
    """The full synthetic catalogue (about 150 SKUs). Deterministic: no randomness involved."""
    return Catalogue(skus=[to_sku(category, spec) for category, spec in sku_specs()])
