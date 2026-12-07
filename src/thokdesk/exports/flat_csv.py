"""A flat CSV of invoice lines for Marg, Busy, Excel or any GST return tool.

One row per invoice line. Amounts are exact rupees with two decimals (``1234.50``), so the line
columns of one invoice add up to its ``invoice_total`` to the paisa. The file starts with a
UTF-8 byte order mark so Excel shows Hindi shop names correctly.

Text cells that begin with ``=``, ``+``, ``-``, ``@``, a tab or a carriage return get a leading
apostrophe, so a spreadsheet never runs a shop name as a formula.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping

from thokdesk.domain import Catalogue, Customer
from thokdesk.exports.common import (
    clean_text,
    gst_rate,
    is_local,
    party_names,
    quantity_of,
    rate_per_unit,
    rupees,
    state_name,
)
from thokdesk.orders.ledger import DISTRIBUTOR_STATE, TaxInvoice

COLUMNS: tuple[str, ...] = (
    "invoice_number",
    "invoice_date",
    "due_date",
    "order_id",
    "customer_id",
    "party_name",
    "party_gstin",
    "place_of_supply",
    "supply_type",
    "line_no",
    "sku_id",
    "item_name",
    "hsn",
    "quantity",
    "unit",
    "billed_qty",
    "billed_unit",
    "rate_excl_gst",
    "price_incl_gst",
    "gst_rate",
    "taxable_value",
    "cgst",
    "sgst",
    "igst",
    "line_total",
    "invoice_total",
)
"""Column order. ``quantity``/``unit`` are as ordered; ``billed_qty``/``billed_unit`` are in
pieces where the unit converts (as in the Tally file). ``rate_excl_gst`` is per billed unit."""

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _text(value: object) -> str:
    text = clean_text(value)
    return f"'{text}" if text.startswith(_FORMULA_START) else text


def invoices_csv(
    invoices: Iterable[TaxInvoice],
    customers: Mapping[str, Customer],
    catalogue: Catalogue,
) -> bytes:
    """The CSV document for ``invoices``, as UTF-8 bytes with a byte order mark."""
    parties = party_names(customers.values())
    skus = catalogue.by_id()
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for invoice in invoices:
        customer = customers.get(invoice.customer_id)
        code = invoice.gst_state_code or DISTRIBUTOR_STATE
        for line in invoice.lines:
            billed_qty, billed_unit = quantity_of(line, skus.get(line.sku_id))
            writer.writerow(
                (
                    _text(invoice.invoice_id),
                    invoice.issued_on.isoformat(),
                    invoice.due_on.isoformat(),
                    _text(invoice.order_id or ""),
                    _text(invoice.customer_id),
                    _text(parties.get(invoice.customer_id, invoice.customer_id)),
                    _text(customer.gstin or "") if customer is not None else "",
                    _text(f"{code}-{state_name(code)}"),
                    "intra-state" if is_local(code) else "inter-state",
                    line.line_no,
                    _text(line.sku_id),
                    _text(line.description),
                    _text(line.hsn),
                    line.quantity,
                    line.unit.value,
                    billed_qty,
                    billed_unit,
                    rate_per_unit(line.taxable_paise, billed_qty),
                    rupees(line.unit_price_paise),
                    gst_rate(line.gst_bp),
                    rupees(line.taxable_paise),
                    rupees(line.cgst_paise),
                    rupees(line.sgst_paise),
                    rupees(line.igst_paise),
                    rupees(line.total_paise),
                    rupees(invoice.amount_paise),
                )
            )
    return out.getvalue().encode("utf-8-sig")
