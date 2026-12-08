"""A one-page GST invoice PDF built only from the stored invoice record.

Every figure on the page is read from the ``TaxInvoice`` the ledger stored when the owner
approved the order (line quantities, rates, taxable values, CGST/SGST/IGST and totals in
paise); nothing is recomputed or rounded again here. Amounts are printed as ``Rs.`` because the
PDF uses the built-in Helvetica font, which has no rupee glyph. When the distributor's name says
it is synthetic, the page is headed "Synthetic demo invoice".
"""

from __future__ import annotations

from fpdf import FPDF

from thokdesk.domain.customers import Customer
from thokdesk.orders.ledger import TaxInvoice
from thokdesk.pricing import format_inr

UNIT_LABEL = {"case": "case", "inner": "inner", "piece": "pc", "strip": "strip", "dozen": "dozen"}


def rupees(paise: int) -> str:
    """``format_inr`` with ``Rs.`` for the rupee sign (Helvetica has no ₹)."""
    return format_inr(paise).replace("₹", "Rs. ")


def _latin1(text: str) -> str:
    text = text.replace("₹", "Rs.").replace("’", "'")
    return text.encode("latin-1", "replace").decode("latin-1")


def invoice_pdf(
    invoice: TaxInvoice,
    *,
    distributor: str,
    shop: Customer,
    payment_qr_png: bytes | None = None,
    payment_note: str | None = None,
) -> bytes:
    """The invoice as PDF bytes. ``payment_qr_png`` adds a payment QR with ``payment_note``."""
    synthetic = "synthetic" in distributor.lower()
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_title(f"Invoice {invoice.invoice_id}")

    pdf.set_font("helvetica", "B", 16)
    title = "Synthetic demo invoice" if synthetic else "Tax invoice"
    pdf.cell(0, 9, title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("helvetica", size=10)
    pdf.cell(0, 6, _latin1(distributor), new_x="LMARGIN", new_y="NEXT")
    if synthetic:
        pdf.set_font("helvetica", "I", 9)
        pdf.cell(0, 5, "Not a real invoice. Shops, prices and amounts are made up.")
        pdf.ln(6)
    pdf.ln(3)

    pdf.set_font("helvetica", size=10)
    facts = [
        ("Invoice", invoice.invoice_id),
        ("Order", invoice.order_id or "-"),
        ("Issued", invoice.issued_on.isoformat()),
        ("Due", invoice.due_on.isoformat()),
        ("Bill to", f"{shop.shop_name}, {shop.area}"),
        ("Shop GSTIN", shop.gstin or "Unregistered"),
        ("Place of supply (state code)", invoice.gst_state_code or "-"),
    ]
    for label, value in facts:
        pdf.set_font("helvetica", "B", 9)
        pdf.cell(55, 6, label)
        pdf.set_font("helvetica", size=9)
        pdf.cell(0, 6, _latin1(value), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    inter_state = any(line.igst_paise for line in invoice.lines)
    tax_head = ("IGST",) if inter_state else ("CGST", "SGST")
    headings = ("#", "Item", "HSN", "Qty", "Rate", "Taxable", "GST %", *tax_head, "Total")
    widths = (5, 40, 12, 11, 13, 14, 8, *((13,) if inter_state else (12, 12)), 15)
    pdf.set_font("helvetica", size=8)
    with pdf.table(
        col_widths=widths,
        text_align=("LEFT", "LEFT", "LEFT", *(["RIGHT"] * (len(headings) - 3))),
        line_height=5,
    ) as table:
        row = table.row()
        for heading in headings:
            row.cell(heading)
        for line in invoice.lines:
            row = table.row()
            taxes = (
                (rupees(line.igst_paise),)
                if inter_state
                else (rupees(line.cgst_paise), rupees(line.sgst_paise))
            )
            for value in (
                str(line.line_no),
                _latin1(line.description),
                line.hsn,
                f"{line.quantity} {UNIT_LABEL.get(line.unit.value, line.unit.value)}",
                rupees(line.unit_price_paise),
                rupees(line.taxable_paise),
                f"{line.gst_bp / 100:g}",
                *taxes,
                rupees(line.total_paise),
            ):
                row.cell(value)
    pdf.ln(4)

    totals = [("Taxable value", sum(line.taxable_paise for line in invoice.lines))]
    if inter_state:
        totals.append(("IGST", sum(line.igst_paise for line in invoice.lines)))
    else:
        totals.append(("CGST", sum(line.cgst_paise for line in invoice.lines)))
        totals.append(("SGST", sum(line.sgst_paise for line in invoice.lines)))
    totals += [
        ("Invoice total", invoice.amount_paise),
        ("Paid", invoice.paid_paise),
        ("Balance due", invoice.outstanding_paise),
    ]
    for label, paise in totals:
        strong = label in ("Invoice total", "Balance due")
        pdf.set_font("helvetica", "B" if strong else "", 10)
        pdf.cell(140, 6, label, align="R")
        pdf.cell(0, 6, rupees(paise), align="R", new_x="LMARGIN", new_y="NEXT")

    if payment_qr_png is not None:
        pdf.ln(6)
        pdf.set_font("helvetica", "B", 10)
        pdf.cell(0, 6, "Pay by UPI", new_x="LMARGIN", new_y="NEXT")
        pdf.image(payment_qr_png, w=38)
        if payment_note:
            pdf.set_font("helvetica", size=8)
            pdf.multi_cell(0, 4, _latin1(payment_note))

    pdf.ln(6)
    pdf.set_font("helvetica", "I", 8)
    pdf.multi_cell(
        0,
        4,
        "Issued by ThokDesk after the owner approved the order. Every figure comes from the "
        "stored invoice record.",
    )
    return bytes(pdf.output())


__all__ = ["invoice_pdf", "rupees"]
