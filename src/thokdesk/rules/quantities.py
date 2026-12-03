"""Turn "quantity in a trade unit" into integer pieces.

``1.5 peti`` of a 24-piece case is 36 pieces. ``1.5 peti`` of a 25-piece case is 37.5 pieces,
which cannot be shipped, so the line needs a clarification instead of a guess.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from thokdesk.domain import (
    Catalogue,
    LineStatus,
    MatchStatus,
    Order,
    OrderLine,
    ReasonCode,
    Sku,
    UnitKind,
)
from thokdesk.rules.labels import format_qty

# Reason codes this module derives from the line itself; recomputed on every call.
QUANTITY_CODES = frozenset(
    {ReasonCode.QTY_MISSING, ReasonCode.UNIT_MISSING, ReasonCode.QTY_ANOMALY}
)

# Match statuses that name one SKU. UNIT_MISSING means the SKU is clear but the unit is not.
SKU_KNOWN_STATUSES = frozenset({MatchStatus.MATCHED, MatchStatus.UNIT_MISSING})


@dataclass(frozen=True)
class QuantityIssue:
    """Why a line's quantity could not be turned into whole pieces."""

    code: ReasonCode
    kind: str  # Clarification.kind: "quantity" or "unit"
    detail: str  # plain English, for Decision.explanation
    exact_pieces: Decimal | None = None  # set when the pieces came out fractional


def resolve_quantities(order: Order, catalogue: Catalogue) -> Order:
    """Return a copy of ``order`` with ``sku_id``, ``unit``, ``qty_in_unit`` and ``qty_pieces``
    filled on every line whose SKU is known.

    Lines with a missing quantity get ``QTY_MISSING``; a missing or inapplicable unit gets
    ``UNIT_MISSING``; a quantity that is not a whole number of pieces gets ``QTY_ANOMALY``. Such
    lines keep ``qty_pieces=None`` and are marked ``NEEDS_CLARIFICATION``. The input is not
    modified, and calling this twice gives the same result.
    """
    skus = catalogue.by_id()
    return order.model_copy(update={"lines": [resolve_line(line, skus)[0] for line in order.lines]})


def resolve_line(line: OrderLine, skus: dict[str, Sku]) -> tuple[OrderLine, QuantityIssue | None]:
    """Resolve one line; returns the updated copy and the issue that blocks it, if any."""
    if line.status is LineStatus.REMOVED:
        return line, None
    sku_id = line.sku_id or _sku_from_match(line)
    unit = line.unit or line.draft.unit
    qty = line.qty_in_unit if line.qty_in_unit is not None else line.draft.quantity
    update: dict[str, object] = {"sku_id": sku_id, "unit": unit, "qty_in_unit": qty}
    sku = skus.get(sku_id) if sku_id else None
    if sku is None:
        return line.model_copy(update=update), None

    pieces, issue = _pieces(sku, qty, unit)
    codes = [code for code in line.reason_codes if code not in QUANTITY_CODES]
    if issue is not None:
        codes.append(issue.code)
        update["status"] = LineStatus.NEEDS_CLARIFICATION
    update |= {"qty_pieces": pieces, "reason_codes": codes}
    return line.model_copy(update=update), issue


def _sku_from_match(line: OrderLine) -> str | None:
    if line.match is not None and line.match.status in SKU_KNOWN_STATUSES:
        return line.match.sku_id
    return None


def _pieces(
    sku: Sku, qty: Decimal | None, unit: UnitKind | None
) -> tuple[int | None, QuantityIssue | None]:
    if qty is None or qty <= 0:
        return None, QuantityIssue(ReasonCode.QTY_MISSING, "quantity", "no usable quantity")
    if unit is None:
        return None, QuantityIssue(
            ReasonCode.UNIT_MISSING, "unit", "the unit (case, box or piece) is not stated"
        )
    per_unit = sku.pieces_per(unit)
    if per_unit is None:
        return None, QuantityIssue(
            ReasonCode.UNIT_MISSING, "unit", f"the unit '{unit}' does not apply to this item"
        )
    exact = qty * per_unit
    if exact != exact.to_integral_value():
        return None, QuantityIssue(
            ReasonCode.QTY_ANOMALY,
            "quantity",
            f"{format_qty(qty)} {unit} is {format_qty(exact)} pieces, not a whole number",
            exact_pieces=exact,
        )
    return int(exact), None
