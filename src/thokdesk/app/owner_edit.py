"""The owner edits an order before approving it: change a line's product, unit or quantity,
remove a line, or add one.

An edit never approves anything. The order goes back through the rules (pricing, stock, credit,
quantity checks) and the shop gets a fresh read-back to confirm, after which it returns to the
owner's queue as usual (``AWAITING_OWNER_APPROVAL -> AWAITING_CUSTOMER_CONFIRMATION`` in the
state machine). Edits are checked against the exact order version the owner saw.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from thokdesk.domain.enums import LineStatus, MatchStatus, OrderStatus, ReasonCode, UnitKind
from thokdesk.domain.messages import GateResult
from thokdesk.domain.orders import MatchResult, Order, OrderLine, OrderLineDraft

if TYPE_CHECKING:
    from thokdesk.app.pipeline import Pipeline

EDITABLE = frozenset(
    {
        OrderStatus.AWAITING_OWNER_APPROVAL,
        OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
        OrderStatus.NEEDS_CLARIFICATION,
    }
)


class OwnerEditError(ValueError):
    """An edit that cannot be applied; ``status`` is the HTTP status that fits."""

    def __init__(self, message: str, status: int = 422) -> None:
        """Keep the message and the status."""
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class LineChange:
    """Change one existing line. ``None`` fields stay as they are."""

    line_no: int
    sku_id: str | None = None
    unit: UnitKind | None = None
    qty: Decimal | None = None
    remove: bool = False


@dataclass(frozen=True)
class NewLine:
    """A line the owner adds."""

    sku_id: str
    unit: UnitKind
    qty: Decimal


@dataclass
class EditResult:
    """The order after the edit and every message sent because of it."""

    order: Order
    results: list[GateResult] = field(default_factory=list)


def owner_edit(
    p: Pipeline,
    order_id: str,
    *,
    version: int,
    changes: list[LineChange],
    additions: list[NewLine],
    note: str | None = None,
    actor: str = "owner",
) -> EditResult:
    """Apply the edits to ``order_id`` (seen at ``version``), re-decide it and send the shop a
    new read-back. Runs under the order's lock.

    Raises:
        OwnerEditError: unknown order (404), stale version (409), order not editable, unknown
            line or SKU, a unit the SKU does not sell in, a non-positive quantity, or nothing
            left on the order.
    """
    if not changes and not additions:
        raise OwnerEditError("nothing to change")
    with p.order_lock(order_id):
        order = p.store.get_order(order_id)
        if order is None:
            raise OwnerEditError("no such order", 404)
        if order.version != version:
            raise OwnerEditError(
                f"order changed: you saw version {version}, it is now {order.version}", 409
            )
        if order.status not in EDITABLE:
            raise OwnerEditError(f"an order that is {order.status.value} cannot be edited")
        skus = p.world.catalogue.by_id()
        lines = {line.line_no: line for line in order.lines}
        summary: list[dict[str, Any]] = []
        for change in changes:
            line = lines.get(change.line_no)
            if line is None:
                raise OwnerEditError(f"no line {change.line_no}")
            lines[change.line_no] = _changed(line, change, skus)
            summary.append({"line_no": change.line_no, **_describe(change)})
        next_no = max(lines, default=0) + 1
        for addition in additions:
            _check_sku_unit(addition.sku_id, addition.unit, addition.qty, skus)
            lines[next_no] = _new_line(next_no, addition)
            summary.append({"line_no": next_no, "added": True, **_describe(addition)})
            next_no += 1
        if all(line.status is LineStatus.REMOVED for line in lines.values()):
            raise OwnerEditError("that would remove every line; reject the order instead")

        edited = order.model_copy(
            update={
                "lines": [lines[no] for no in sorted(lines)],
                "reason_codes": _with(order.reason_codes, ReasonCode.OWNER_EDITED),
            }
        )
        if edited.status is OrderStatus.AWAITING_OWNER_APPROVAL:
            edited = p.move(edited, OrderStatus.AWAITING_CUSTOMER_CONFIRMATION)
        customer = p.world.customer(order.customer_id)
        decision = p.decide(edited, customer)
        p.save_decision(decision)
        p.audit(
            "owner_edited",
            {
                "actor": actor,
                "from_version": version,
                "version": decision.order.version,
                "changes": summary,
                "note": note,
            },
            order_id=order_id,
        )
        results = p.reply(decision, customer)
        return EditResult(order=decision.order, results=results)


def _with(codes: list[ReasonCode], code: ReasonCode) -> list[ReasonCode]:
    return codes if code in codes else [*codes, code]


def _check_sku_unit(sku_id: str, unit: UnitKind | None, qty: Decimal | None, skus: dict) -> None:
    sku = skus.get(sku_id)
    if sku is None or not sku.active:
        raise OwnerEditError(f"no active SKU {sku_id}")
    if unit is not None and sku.pieces_per(unit) is None:
        raise OwnerEditError(f"{sku_id} is not sold by the {unit.value}")
    if qty is not None and qty <= 0:
        raise OwnerEditError("quantity must be positive; use remove to drop a line")


def _changed(line: OrderLine, change: LineChange, skus: dict) -> OrderLine:
    if change.remove:
        return line.model_copy(
            update={
                "status": LineStatus.REMOVED,
                "filled_pieces": None,
                "quote": None,
                "reason_codes": _with(line.reason_codes, ReasonCode.OWNER_EDITED),
            }
        )
    sku_id = change.sku_id or line.sku_id
    if sku_id is None:
        raise OwnerEditError(f"line {change.line_no} has no product yet; choose a sku_id")
    unit = change.unit or line.unit or line.draft.unit
    _check_sku_unit(sku_id, change.unit or None, change.qty, skus)
    if change.unit is None and unit is not None and skus[sku_id].pieces_per(unit) is None:
        raise OwnerEditError(f"{sku_id} is not sold by the {unit.value}; give a unit")
    update: dict[str, Any] = {
        "sku_id": sku_id,
        "unit": unit,
        "qty_in_unit": change.qty if change.qty is not None else line.qty_in_unit,
        "qty_pieces": None,
        "filled_pieces": None,
        "quote": None,
        "status": LineStatus.PENDING,
        "reason_codes": _with(
            [c for c in line.reason_codes if c not in _MATCH_DOUBTS], ReasonCode.OWNER_EDITED
        ),
    }
    if change.sku_id is not None:
        update["match"] = _owner_match(sku_id)
    return line.model_copy(update=update)


_MATCH_DOUBTS = frozenset(
    {
        ReasonCode.LOW_MATCH_CONFIDENCE,
        ReasonCode.AMBIGUOUS_MATCH,
        ReasonCode.NO_MATCH,
        ReasonCode.UNIT_MISSING,
        ReasonCode.QTY_MISSING,
    }
)


def _owner_match(sku_id: str) -> MatchResult:
    return MatchResult(
        status=MatchStatus.MATCHED,
        sku_id=sku_id,
        confidence=1.0,
        reason_codes=[ReasonCode.OWNER_EDITED],
    )


def _new_line(line_no: int, addition: NewLine) -> OrderLine:
    text = f"{addition.qty} {addition.unit.value} {addition.sku_id}"
    return OrderLine(
        line_no=line_no,
        draft=OrderLineDraft(
            raw_text=text,
            product_text=addition.sku_id,
            quantity=addition.qty,
            unit=addition.unit,
            source="owner",
        ),
        match=_owner_match(addition.sku_id),
        sku_id=addition.sku_id,
        unit=addition.unit,
        qty_in_unit=addition.qty,
        reason_codes=[ReasonCode.OWNER_EDITED],
    )


def _describe(item: LineChange | NewLine) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(item, LineChange) and item.remove:
        return {"removed": True}
    if item.sku_id is not None:
        out["sku_id"] = item.sku_id
    if item.unit is not None:
        out["unit"] = item.unit.value
    if item.qty is not None:
        out["qty"] = str(item.qty)
    return out
