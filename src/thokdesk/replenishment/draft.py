"""Draft a purchase order for the warehouse, and build demand history from orders.

``draft_purchase_order`` is deterministic and never sends anything. It returns a
``DraftPurchaseOrder`` in ``AWAITING_APPROVAL`` (or ``DRAFT`` when nothing is orderable) that
waits for a person to call ``approve()``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta

from thokdesk.domain import Catalogue, CustomerHistory, Order, PurchaseHistoryItem, World
from thokdesk.domain.enums import LineStatus, OrderStatus
from thokdesk.replenishment.classify import abc_classes
from thokdesk.replenishment.codes import DemandSource, POStatus
from thokdesk.replenishment.explain import PoTotals, po_summary
from thokdesk.replenishment.lines import unique_codes
from thokdesk.replenishment.models import (
    CompanyAsk,
    DemandHistory,
    DraftPurchaseOrder,
    ReplenishmentPolicy,
    StockPosition,
    SupplierTerms,
)
from thokdesk.replenishment.planner import SkuContext, plan_sku
from thokdesk.replenishment.routing import Book, fund, route
from thokdesk.replenishment.rules import (
    missing_terms_for_ask,
    missing_terms_for_shortfall,
    not_in_catalogue,
)

_SKIPPED_LINES = frozenset({LineStatus.REMOVED, LineStatus.NEEDS_CLARIFICATION})
_SHORT_LINES = frozenset({LineStatus.PART_FILLED, LineStatus.OUT_OF_STOCK})


def draft_purchase_order(
    world: World,
    demand: Mapping[str, DemandHistory],
    terms: Mapping[str, SupplierTerms],
    policy: ReplenishmentPolicy,
    *,
    trigger_order: Order | None = None,
    positions: Mapping[str, StockPosition] | None = None,
    company_asks: Sequence[CompanyAsk] = (),
    po_draft_id: str | None = None,
) -> DraftPurchaseOrder:
    """Draft one supplier's purchase order. It is never sent and never approved here.

    ``demand`` and ``terms`` are keyed by SKU id; ``terms`` must name exactly one supplier (call
    once per supplier). ``trigger_order`` adds its unfilled pieces as backorders. ``positions``
    adds on-order and expiry facts. ``company_asks`` are salesman or scheme quantities checked
    for push (one per SKU; a later ask replaces an earlier one).
    """
    supplier_id = _single_supplier(terms)
    supplied = {t.sku_id: t for t in terms.values()}
    trigger_id = trigger_order.order_id if trigger_order else None
    shortfall = (
        _shortfall(trigger_order) if trigger_order and policy.count_trigger_shortfall else {}
    )
    asks = {a.sku_id: a for a in company_asks}
    book = Book()
    for sku_id in sorted(shortfall.keys() - supplied.keys()):
        book.flag(sku_id, missing_terms_for_shortfall(sku_id, shortfall[sku_id], trigger_id or ""))
    for sku_id in sorted(asks.keys() - supplied.keys()):
        book.flag(sku_id, missing_terms_for_ask(asks[sku_id]))

    catalogue = world.catalogue.by_id()
    available = {s.sku_id: s.available_pieces for s in world.stock}
    known_positions = positions or {}
    abc = abc_classes({k: _sales_value(demand.get(k), t) for k, t in supplied.items()})
    for sku_id in sorted(supplied):
        sku = catalogue.get(sku_id)
        if sku is None:
            book.flag(sku_id, not_in_catalogue(sku_id))
            continue
        ctx = SkuContext(
            sku=sku,
            terms=supplied[sku_id],
            history=demand.get(sku_id),
            abc=abc[sku_id],
            available_pieces=available.get(sku_id, 0),
            position=known_positions.get(sku_id, StockPosition(sku_id=sku_id)),
            backorder_pieces=shortfall.get(sku_id, 0),
            ask=asks.get(sku_id),
        )
        route(book, plan_sku(ctx, policy, world.today), policy)

    lines, deferred = fund(book, policy, trigger_id)
    po_id = po_draft_id or "-".join(
        p for p in ("PO", supplier_id, f"{world.today:%Y%m%d}", trigger_id) if p
    )
    totals = PoTotals(
        po_draft_id=po_id,
        supplier_id=supplier_id,
        lines=len(lines),
        cases=sum(line.cases for line in lines),
        total_paise=sum(line.line_total_paise for line in lines),
        budget_paise=policy.cash_budget_paise,
        deferred_paise=deferred,
        held=len(book.held),
        questions=len(book.questions),
        trigger_order_id=trigger_id,
        short_pieces=sum(shortfall.values()),
    )
    summary_en, summary_hi = po_summary(totals)
    codes = unique_codes(
        [
            *(f.code for f in book.po_findings),
            *(c for line in lines for c in line.reason_codes),
            *(c for held in book.held for c in held.reason_codes),
        ]
    )
    return DraftPurchaseOrder(
        po_draft_id=po_id,
        supplier_id=supplier_id,
        created_on=world.today,
        status=POStatus.AWAITING_APPROVAL if lines else POStatus.DRAFT,
        trigger_order_id=trigger_id,
        lines=lines,
        held_lines=book.held,
        questions=book.questions,
        total_cases=totals.cases,
        total_paise=totals.total_paise,
        budget_paise=policy.cash_budget_paise,
        deferred_paise=deferred,
        reason_codes=codes,
        findings=book.po_findings,
        summary_en=summary_en,
        summary_hi=summary_hi,
    )


def _single_supplier(terms: Mapping[str, SupplierTerms]) -> str:
    suppliers = {t.supplier_id for t in terms.values()}
    if len(suppliers) != 1:
        raise ValueError(
            f"terms must name exactly one supplier, got {sorted(suppliers)}; "
            "draft one PO per supplier"
        )
    return suppliers.pop()


def _shortfall(order: Order) -> dict[str, int]:
    """Unfilled pieces per SKU on a part-filled or out-of-stock order."""
    short: dict[str, int] = {}
    for line in order.lines:
        if line.sku_id is None or line.status not in _SHORT_LINES or not line.qty_pieces:
            continue
        missing = line.qty_pieces - (line.filled_pieces or 0)
        if missing > 0:
            short[line.sku_id] = short.get(line.sku_id, 0) + missing
    return short


def _sales_value(history: DemandHistory | None, terms: SupplierTerms) -> int:
    """Sales value of the history in paise at the purchase rate (for ABC)."""
    if history is None:
        return 0
    return round(sum(history.pieces) * terms.price_per_case_paise / terms.case_pack)


# --------------------------------------------------------------------------- demand history


def demand_from_orders(
    orders: Iterable[Order],
    catalogue: Catalogue,
    *,
    histories: Iterable[CustomerHistory] = (),
    end_on: date | None = None,
    window_days: int = 56,
) -> dict[str, DemandHistory]:
    """Daily demand per SKU from committed orders or shop purchase summaries.

    * For approved, dispatched and delivered orders use the requested pieces (``qty_pieces``).
      This preserves demand for part-fills and stock-outs. Removed and unclear lines are skipped.
    * The series runs from the later of ``end_on - window_days + 1`` and the first approved
      order, to ``end_on`` (default: the latest date seen).
    * SKUs with no approved-order lines but with ``CustomerHistory`` items get an estimate: each
      shop's median quantity placed ``times_ordered`` times, evenly spaced back from
      ``last_ordered_on`` across ``window_days``. This assumes the summaries describe the last
      ``window_days``. Such series are marked ``CUSTOMER_HISTORY``.
    """
    known = catalogue.by_id()
    dated = list(_approved_demand(orders, known.keys()))
    items = [i for h in histories for i in h.items.values() if i.sku_id in known]
    seen = [day for day, _, _ in dated] + [i.last_ordered_on for i in items]
    if not seen:
        return {}
    end = end_on or max(seen)
    start = end - timedelta(days=window_days - 1)
    if dated:
        start = max(start, min(day for day, _, _ in dated))
    length = (end - start).days + 1
    if length <= 0:
        return {}
    from_orders: dict[str, list[int]] = {}
    for day, sku_id, qty in dated:
        if start <= day <= end:
            from_orders.setdefault(sku_id, [0] * length)[(day - start).days] += qty
    estimated: dict[str, list[int]] = {}
    for item in items:
        if item.sku_id in from_orders:
            continue
        series = estimated.setdefault(item.sku_id, [0] * length)
        for day in _spread(item, window_days):
            if start <= day <= end:
                series[(day - start).days] += item.median_qty_pieces
    result = {
        sku_id: DemandHistory(sku_id=sku_id, end_on=end, pieces=tuple(series))
        for sku_id, series in from_orders.items()
    }
    for sku_id, series in estimated.items():
        result[sku_id] = DemandHistory(
            sku_id=sku_id,
            end_on=end,
            pieces=tuple(series),
            source=DemandSource.CUSTOMER_HISTORY,
        )
    return dict(sorted(result.items()))


def _approved_demand(
    orders: Iterable[Order], known: Iterable[str]
) -> Iterable[tuple[date, str, int]]:
    known_ids = set(known)
    for order in orders:
        if order.status not in (
            OrderStatus.APPROVED,
            OrderStatus.DISPATCHED,
            OrderStatus.DELIVERED,
        ):
            continue
        day = order.created_at.date()
        for line in order.lines:
            if line.status in _SKIPPED_LINES or line.sku_id not in known_ids:
                continue
            if line.qty_pieces and line.qty_pieces > 0:
                yield day, line.sku_id, line.qty_pieces


def _spread(item: PurchaseHistoryItem, window_days: int) -> list[date]:
    if item.times_ordered <= 0:
        return []
    gap = window_days / item.times_ordered
    return [
        item.last_ordered_on - timedelta(days=round(k * gap)) for k in range(item.times_ordered)
    ]
