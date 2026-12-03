"""Trade units to integer pieces."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tests.rules.factories import CATALOGUE, KURKURE, OIL, PARLE, SURF, line, order
from thokdesk.domain import LineStatus, MatchStatus, OrderLine, ReasonCode, UnitKind
from thokdesk.rules import resolve_quantities


def _resolve_one(order_line: OrderLine) -> OrderLine:
    return resolve_quantities(order(order_line), CATALOGUE).lines[0]


@pytest.mark.parametrize(
    ("sku_id", "qty", "unit", "pieces"),
    [
        (PARLE, "2", UnitKind.CASE, 288),
        (SURF, "1.5", UnitKind.CASE, 36),  # dedh peti of a 24-piece case
        (SURF, "3", UnitKind.INNER, 18),
        (SURF, "2.5", UnitKind.DOZEN, 30),  # dhai darjan
        (KURKURE, "3", UnitKind.STRIP, 36),
        (PARLE, "1", UnitKind.GROSS, 144),
        (PARLE, "40", UnitKind.PIECE, 40),
    ],
)
def test_units_convert_to_pieces(sku_id: str, qty: str, unit: UnitKind, pieces: int) -> None:
    resolved = _resolve_one(line(1, "x", sku_id, qty, unit))
    assert resolved.qty_pieces == pieces
    assert resolved.sku_id == sku_id
    assert resolved.unit is unit
    assert resolved.qty_in_unit == Decimal(qty)
    assert resolved.reason_codes == []


def test_fractional_pieces_need_clarification() -> None:
    resolved = _resolve_one(line(1, "dedh peti fortune", OIL, "1.5", UnitKind.CASE))
    assert resolved.qty_pieces is None
    assert resolved.status is LineStatus.NEEDS_CLARIFICATION
    assert resolved.reason_codes == [ReasonCode.QTY_ANOMALY]


@pytest.mark.parametrize("qty", [None, "0", "-2"])
def test_missing_or_non_positive_quantity(qty: str | None) -> None:
    resolved = _resolve_one(line(1, "parle", PARLE, qty, UnitKind.CASE))
    assert resolved.qty_pieces is None
    assert resolved.reason_codes == [ReasonCode.QTY_MISSING]


@pytest.mark.parametrize("unit", [None, UnitKind.INNER, UnitKind.KG, UnitKind.BAG])
def test_missing_or_inapplicable_unit(unit: UnitKind | None) -> None:
    resolved = _resolve_one(line(1, "parle 5", PARLE, "5", unit))  # Parle-G has no inner pack
    assert resolved.qty_pieces is None
    assert resolved.reason_codes == [ReasonCode.UNIT_MISSING]


def test_ambiguous_match_leaves_the_sku_unset() -> None:
    resolved = _resolve_one(
        line(1, "lux", "LUX-ROSE-100G", "2", UnitKind.CASE, status=MatchStatus.AMBIGUOUS)
    )
    assert resolved.sku_id is None
    assert resolved.qty_pieces is None


def test_unit_missing_match_still_names_the_sku() -> None:
    resolved = _resolve_one(line(1, "surf 2", SURF, "2", None, status=MatchStatus.UNIT_MISSING))
    assert resolved.sku_id == SURF
    assert resolved.reason_codes == [ReasonCode.UNIT_MISSING]


def test_resolved_line_values_win_over_the_draft() -> None:
    answered = line(1, "parle 5", PARLE, "5", None).model_copy(
        update={"unit": UnitKind.CASE, "qty_in_unit": Decimal("3")}
    )
    assert _resolve_one(answered).qty_pieces == 432


def test_answering_a_question_clears_the_old_code() -> None:
    first = _resolve_one(line(1, "parle 5", PARLE, "5", None))
    answered = first.model_copy(update={"unit": UnitKind.CASE})
    assert _resolve_one(answered).reason_codes == []


def test_resolve_is_pure_and_idempotent() -> None:
    original = order(line(1, "2 peti parle", PARLE, "2", UnitKind.CASE))
    snapshot = original.model_dump()
    once = resolve_quantities(original, CATALOGUE)
    twice = resolve_quantities(once, CATALOGUE)
    assert original.model_dump() == snapshot
    assert once == twice


def test_removed_lines_are_left_alone() -> None:
    removed = line(1, "parle", PARLE, None, None).model_copy(update={"status": LineStatus.REMOVED})
    assert _resolve_one(removed) == removed
