"""Button labels for clarification options."""

from __future__ import annotations

from decimal import Decimal

from tests.rules.factories import CATALOGUE, LUX_JASMINE, LUX_ROSE, SURF
from thokdesk.domain import Language, UnitKind
from thokdesk.rules.labels import (
    fit_label,
    format_qty,
    qty_with_pieces_label,
    sku_labels,
    unique_labels,
)


def test_format_qty_drops_trailing_zeros() -> None:
    assert format_qty(Decimal("2.50")) == "2.5"
    assert format_qty(Decimal("1E+2")) == "100"
    assert format_qty(7) == "7"


def test_fit_label_cuts_with_an_ellipsis() -> None:
    assert fit_label("  short   label ", 20) == "short label"
    cut = fit_label("Surf Excel Easy Wash Detergent", 20)
    assert len(cut) == 20 and cut.endswith("…")


def test_unique_labels_numbers_repeats_within_the_limit() -> None:
    labels = unique_labels(["Lux 100 g", "Lux 100 g", "Dove"], 20)
    assert labels == ["Lux 100 g 1", "Lux 100 g 2", "Dove"]
    long = unique_labels(["x" * 20, "x" * 20], 20)
    assert all(len(label) <= 20 for label in long) and len(set(long)) == 2


def test_sku_labels_pick_one_style_that_fits_and_differs() -> None:
    skus = [CATALOGUE.get(LUX_ROSE), CATALOGUE.get(LUX_JASMINE), CATALOGUE.get(SURF)]
    assert sku_labels(skus, 20) == ["Lux Rose", "Lux Jasmine", "Surf Excel Easy Wash"]


def test_sku_labels_fall_back_to_numbered_names() -> None:
    twin = CATALOGUE.get(SURF)
    labels = sku_labels([twin, twin], 20)
    assert len(set(labels)) == 2 and all(len(label) <= 20 for label in labels)


def test_quantity_label_drops_pieces_when_too_long() -> None:
    assert qty_with_pieces_label(2, UnitKind.CASE, 48, Language.HINGLISH, 20) == "2 peti (48 pcs)"
    assert qty_with_pieces_label(100, UnitKind.DOZEN, 1200, Language.HINGLISH, 20) == "100 darjan"
