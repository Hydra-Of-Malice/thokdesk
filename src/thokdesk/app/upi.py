"""UPI payment links for an approved invoice, only when the owner configured a real VPA.

``UPI_VPA`` and ``UPI_PAYEE_NAME`` are both empty by default, and then nothing is added
anywhere: a payment link is never built from a guessed or placeholder VPA. The amount is the
invoice's balance from the ledger, in paise, written with exactly two decimals; no model
touches it. A payment is still recorded only when the owner confirms it (payment claims and
the UTR check stay the only way).
"""

from __future__ import annotations

import io
from urllib.parse import quote

from thokdesk.config import Settings
from thokdesk.orders.ledger import TaxInvoice


def configured(settings: Settings) -> bool:
    """True when both the VPA and the payee name are set."""
    return bool(settings.upi_vpa.strip() and settings.upi_payee_name.strip())


def amount_text(paise: int) -> str:
    """Paise as rupees with exactly two decimals: ``432200`` -> ``"4322.00"``."""
    return f"{paise // 100}.{paise % 100:02d}"


def upi_link(settings: Settings, invoice: TaxInvoice) -> str | None:
    """``upi://pay?pa=…&pn=…&am=…&cu=INR&tn=<invoice>`` for the invoice's balance, or ``None``
    when UPI is not configured or nothing is due."""
    if not configured(settings) or invoice.outstanding_paise <= 0:
        return None
    fields = (
        ("pa", settings.upi_vpa.strip()),
        ("pn", settings.upi_payee_name.strip()),
        ("am", amount_text(invoice.outstanding_paise)),
        ("cu", "INR"),
        ("tn", invoice.invoice_id),
    )
    return "upi://pay?" + "&".join(f"{k}={quote(v, safe='@.-_')}" for k, v in fields)


def qr_png(link: str) -> bytes:
    """A PNG QR code of ``link`` (for the invoice PDF)."""
    import segno

    buffer = io.BytesIO()
    segno.make(link, error="m").save(buffer, kind="png", scale=6, border=2)
    return buffer.getvalue()


__all__ = ["amount_text", "configured", "qr_png", "upi_link"]
