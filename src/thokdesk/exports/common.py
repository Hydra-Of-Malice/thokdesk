"""Shared pieces of the billing exports: names, quantities, amounts and GST state names.

Everything here is deterministic and works from integer paise. No floats are used, so an export
of the same invoices is the same text every time.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict

from thokdesk.domain import Catalogue, Customer, Sku
from thokdesk.orders.ledger import DISTRIBUTOR_STATE, TaxLine

PIECES_UNIT = "Pcs"

# GST state codes as printed on GSTR returns and e-invoices.
STATE_NAMES: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}

# XML 1.0 forbids most control characters even when escaped, and CSV readers choke on them.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f￾￿]")


class TallyLedgers(BaseModel):
    """Ledger names in the distributor's Tally company.

    ``sales`` is a template: ``{rate}`` becomes the line's GST rate (``18``, ``2.5``, ``0``), so
    each rate posts to its own sales ledger, as Tally's GST reports expect.
    """

    model_config = ConfigDict(frozen=True)

    sales: str = "Sales GST {rate}%"
    cgst: str = "CGST"
    sgst: str = "SGST"
    igst: str = "IGST"
    round_off: str = "Round Off"
    party_group: str = "Sundry Debtors"

    def sales_for(self, gst_bp: int) -> str:
        """The sales ledger for a GST rate in basis points."""
        return self.sales.replace("{rate}", gst_rate(gst_bp))


def clean_text(value: object) -> str:
    """Text without the characters XML and CSV cannot carry, outer spaces trimmed."""
    return _CONTROL.sub("", str(value)).strip()


def rupees(paise: int) -> str:
    """Exact rupees with two decimals and no grouping: ``-123456 -> "-1234.56"``."""
    sign = "-" if paise < 0 else ""
    whole, rem = divmod(abs(paise), 100)
    return f"{sign}{whole}.{rem:02d}"


def gst_rate(gst_bp: int) -> str:
    """A GST rate in basis points as a percentage without trailing zeros: 1800 -> "18"."""
    whole, rem = divmod(gst_bp, 100)
    return str(whole) if rem == 0 else f"{whole}.{rem:02d}".rstrip("0")


def rate_per_unit(paise: int, quantity: int) -> str:
    """``paise / quantity`` in rupees, rounded half up to the paisa. A display rate only: the
    exported amount is always the exact line value."""
    value = (Decimal(paise) / Decimal(quantity) / 100).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return f"{value:.2f}"


def state_name(code: str | None) -> str:
    """The GST state name for a two-digit code, or the code itself when unknown."""
    code = code or DISTRIBUTOR_STATE
    return STATE_NAMES.get(code, code)


def is_local(code: str | None) -> bool:
    """True for an intra-state supply (CGST + SGST), False for inter-state (IGST)."""
    return (code or DISTRIBUTOR_STATE) == DISTRIBUTOR_STATE


def _unique(names: dict[str, str]) -> dict[str, str]:
    """Append the id to a name two records share, because Tally names must be unique."""
    seen = Counter(name.casefold() for name in names.values())
    return {
        key: f"{name} ({key})" if seen[name.casefold()] > 1 else name for key, name in names.items()
    }


def party_names(customers: Iterable[Customer]) -> dict[str, str]:
    """Tally ledger name per customer id: the shop name, made unique when two shops share it."""
    return _unique({c.customer_id: clean_text(c.shop_name) or c.customer_id for c in customers})


def item_names(catalogue: Catalogue) -> dict[str, str]:
    """Tally stock item name per SKU id: the invoice name, made unique when two SKUs share it."""
    return _unique({s.sku_id: clean_text(s.name) or s.sku_id for s in catalogue.skus})


def quantity_of(line: TaxLine, sku: Sku | None) -> tuple[int, str]:
    """The line's quantity in pieces (Tally's base unit), or in its own unit if it has none."""
    per = sku.pieces_per(line.unit) if sku is not None else None
    if per is None:
        return line.quantity, clean_text(line.unit.value)
    return line.quantity * per, PIECES_UNIT
