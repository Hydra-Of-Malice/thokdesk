"""Button labels for clarification options."""

from __future__ import annotations

from decimal import Decimal

from tests.rules.factories import CATALOGUE, LUX_JASMINE, LUX_ROSE, SURF
from thokdesk.domain import Language, UnitKind
from thokdesk.rules.labels import (
    fit_label,
    format_qty,
    qty_with_pieces_label,
    reading_labels,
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


def test_reading_labels_start_where_the_readings_differ() -> None:
    long = "lifebuoy 10 wala 1 peti aur maggi 2 dabba"
    short = "lifebuoy 10 wala 1 peti"
    assert reading_labels([long, short], 20) == ["…aur maggi 2 dabba", "…10 wala 1 peti"]
    assert reading_labels(["do peti maggi", "teen peti maggi"], 20) == [
        "do peti maggi",
        "teen peti maggi",
    ]


def test_reading_labels_cut_at_words_and_stay_distinct() -> None:
    a = "maggi do peti surf ek peti parle teen peti"
    b = "maggi do peti, surf ek peti aur parle teen peti"
    labels = reading_labels([a, b], 20)
    assert labels == ["…peti surf ek peti…", "…peti, surf ek peti…"]
    assert all(len(label) <= 20 for label in labels)
    same_start = reading_labels(["x" * 30 + " a", "x" * 30 + " b"], 20)
    assert same_start == ["…a", "…b"]
    numbered = reading_labels(["y" * 30, "y" * 31], 20)
    assert len(set(numbered)) == 2 and all(len(label) <= 20 for label in numbered)
