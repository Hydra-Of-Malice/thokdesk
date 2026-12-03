"""Order-line rows shared by the read-back, the final confirmation and the owner card.

Every figure on a row is copied from the order: the ``LineQuote`` (quantity, unit, unit price,
line total) and the ``OrderLine`` (requested quantity, pieces, filled pieces). Nothing is
recomputed, so the text always matches what the checker compares it with.
"""

from __future__ import annotations

from thokdesk.domain import Catalogue, Language, LineStatus, Order, OrderLine, ReasonCode, UnitKind
from thokdesk.pricing import format_inr
from thokdesk.replies.formatting import format_qty
from thokdesk.replies.templates import phrase, unit_word

_NOT_PRICED = {LineStatus.OUT_OF_STOCK, LineStatus.REMOVED}


def priced_lines(order: Order) -> list[OrderLine]:
    """Lines that carry a quote and will be supplied (fully or in part)."""
    return [
        line
        for line in order.lines
        if line.quote is not None and line.sku_id is not None and line.status not in _NOT_PRICED
    ]


def line_rows(line: OrderLine, *, language: Language, catalogue: Catalogue) -> list[str]:
    """The read-back row for one priced line, plus its part-fill and MOQ notes."""
    quote = line.quote
    if quote is None:
        return []
    row = phrase(
        language,
        "readback.line",
        line_no=str(line.line_no),
        name=catalogue.get(quote.sku_id).name,
        qty=format_qty(quote.qty),
        unit=unit_word(language, quote.unit, quote.qty),
        unit_price=format_inr(quote.unit_price_paise),
        line_total=format_inr(quote.line_total_paise),
    )
    part_filled = line.status is LineStatus.PART_FILLED
    if quote.unit is not UnitKind.PIECE and line.qty_pieces is not None and not part_filled:
        row += phrase(language, "readback.pieces", pieces=format_qty(line.qty_pieces))
    rows = [row]
    asked, unit, filled = line.qty_in_unit, line.unit, line.filled_pieces
    if part_filled and asked is not None and unit is not None and filled is not None:
        rows.append(
            phrase(
                language,
                "readback.part_filled",
                asked_qty=format_qty(asked),
                asked_unit=unit_word(language, unit, asked),
                filled=format_qty(filled),
            )
        )
    if ReasonCode.BELOW_MOQ_STANDARD_RATE in (*quote.reason_codes, *line.reason_codes):
        rows.append(phrase(language, "readback.moq_note"))
    return rows


def out_of_stock_rows(order: Order, *, language: Language, catalogue: Catalogue) -> list[str]:
    """One row per out-of-stock line, named by ``Sku.name`` (or the buyer's words if unmatched)."""
    rows = []
    for line in order.lines:
        if line.status is LineStatus.OUT_OF_STOCK:
            name = catalogue.get(line.sku_id).name if line.sku_id else line.draft.product_text
            rows.append(phrase(language, "readback.out_of_stock", name=name))
    return rows


def order_rows(order: Order, *, language: Language, catalogue: Catalogue) -> list[str]:
    """Rows for every priced line, in order."""
    rows = []
    for line in priced_lines(order):
        rows.extend(line_rows(line, language=language, catalogue=catalogue))
    return rows
