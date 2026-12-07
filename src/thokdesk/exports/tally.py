"""Tally Prime import XML: sales vouchers for invoices, and the masters they need.

Both documents use Tally's import envelope::

    ENVELOPE / HEADER / TALLYREQUEST = "Import Data"
    ENVELOPE / BODY / IMPORTDATA / REQUESTDESC (REPORTNAME, STATICVARIABLES)
                               / REQUESTDATA / TALLYMESSAGE*

A sales voucher is an item invoice. Each line is an ``ALLINVENTORYENTRIES.LIST`` with its taxable
value allocated to the sales ledger for its GST rate. ``LEDGERENTRIES.LIST`` then carries the
party (debit), CGST and SGST (intra-state) or IGST (inter-state), and a Round Off entry when the
invoice total differs from taxable value plus tax. Tally's sign rule: a debit is a negative
amount with ``ISDEEMEDPOSITIVE`` Yes, a credit a positive amount with ``ISDEEMEDPOSITIVE`` No. So
every voucher's amounts sum to exactly zero.

The XML is built with ``xml.etree.ElementTree``, which escapes ``&``, ``<``, ``>`` and quotes;
characters XML cannot carry at all are removed first.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping

from thokdesk.domain import Catalogue, Customer
from thokdesk.exports.common import (
    PIECES_UNIT,
    TallyLedgers,
    clean_text,
    gst_rate,
    item_names,
    party_names,
    quantity_of,
    rate_per_unit,
    rupees,
    state_name,
)
from thokdesk.orders.ledger import TaxInvoice

GST_START = "20170701"  # GST details apply from the day GST began


def _el(parent: ET.Element, tag: str, text: object | None = None, **attrs: str) -> ET.Element:
    node = ET.SubElement(parent, tag, {k: clean_text(v) for k, v in attrs.items()})
    if text is not None:
        node.text = clean_text(text)
    return node


def _yes(flag: bool) -> str:
    return "Yes" if flag else "No"


def _envelope(report: str, company: str | None) -> tuple[ET.Element, ET.Element]:
    root = ET.Element("ENVELOPE")
    _el(_el(root, "HEADER"), "TALLYREQUEST", "Import Data")
    data = _el(_el(root, "BODY"), "IMPORTDATA")
    desc = _el(data, "REQUESTDESC")
    _el(desc, "REPORTNAME", report)
    variables = _el(desc, "STATICVARIABLES")
    if company:
        _el(variables, "SVCURRENTCOMPANY", company)
    return root, _el(data, "REQUESTDATA")


def _serialise(root: ET.Element) -> bytes:
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"


def _ledger_entry(parent: ET.Element, name: str, amount: int, *, party: bool = False) -> ET.Element:
    """A ledger line: negative amounts are debits (deemed positive), positive ones credits."""
    entry = _el(parent, "LEDGERENTRIES.LIST")
    _el(entry, "LEDGERNAME", name)
    _el(entry, "ISDEEMEDPOSITIVE", _yes(amount < 0))
    _el(entry, "ISPARTYLEDGER", _yes(party))
    _el(entry, "AMOUNT", rupees(amount))
    return entry


def voucher_amounts(invoice: TaxInvoice) -> dict[str, int]:
    """The voucher's ledger totals in paise, signed the Tally way (debit negative).

    Keys: ``party``, ``sales`` (all inventory allocations), ``cgst``, ``sgst``, ``igst`` and
    ``round_off``. They always sum to zero.
    """
    taxable = sum(line.taxable_paise for line in invoice.lines)
    taxes = {
        key: sum(getattr(line, f"{key}_paise") for line in invoice.lines)
        for key in ("cgst", "sgst", "igst")
    }
    return {
        "party": -invoice.amount_paise,
        "sales": taxable,
        **taxes,
        "round_off": invoice.amount_paise - taxable - sum(taxes.values()),
    }


def vouchers_xml(
    invoices: Iterable[TaxInvoice],
    customers: Mapping[str, Customer],
    catalogue: Catalogue,
    *,
    ledgers: TallyLedgers | None = None,
    company: str | None = None,
) -> bytes:
    """One Tally sales voucher per invoice, as an importable UTF-8 XML document."""
    ledgers = ledgers or TallyLedgers()
    parties = party_names(customers.values())
    items = item_names(catalogue)
    skus = catalogue.by_id()
    root, request = _envelope("Vouchers", company)
    for invoice in invoices:
        customer = customers.get(invoice.customer_id)
        party = parties.get(invoice.customer_id, invoice.customer_id)
        state = state_name(invoice.gst_state_code)
        message = _el(request, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})
        voucher = _el(
            message,
            "VOUCHER",
            VCHTYPE="Sales",
            ACTION="Create",
            OBJVIEW="Invoice Voucher View",
        )
        _el(voucher, "DATE", invoice.issued_on.strftime("%Y%m%d"))
        _el(voucher, "EFFECTIVEDATE", invoice.issued_on.strftime("%Y%m%d"))
        _el(voucher, "VOUCHERTYPENAME", "Sales")
        _el(voucher, "VOUCHERNUMBER", invoice.invoice_id)
        _el(voucher, "REFERENCE", invoice.order_id or "")
        _el(voucher, "PARTYLEDGERNAME", party)
        _el(voucher, "PARTYNAME", party)
        _el(voucher, "BASICBUYERNAME", party)
        gstin = customer.gstin if customer is not None else None
        _el(voucher, "GSTREGISTRATIONTYPE", "Regular" if gstin else "Unregistered/Consumer")
        if gstin:
            _el(voucher, "PARTYGSTIN", gstin)
        _el(voucher, "STATENAME", state)
        _el(voucher, "PLACEOFSUPPLY", state)
        _el(voucher, "COUNTRYOFRESIDENCE", "India")
        _el(voucher, "NARRATION", f"ThokDesk order {invoice.order_id}, due {invoice.due_on}")
        _el(voucher, "PERSISTEDVIEW", "Invoice Voucher View")
        _el(voucher, "VCHENTRYMODE", "Item Invoice")
        _el(voucher, "ISINVOICE", "Yes")

        for line in invoice.lines:
            sku = skus.get(line.sku_id)
            qty, unit = quantity_of(line, sku)
            entry = _el(voucher, "ALLINVENTORYENTRIES.LIST")
            _el(entry, "STOCKITEMNAME", items.get(line.sku_id, line.description))
            _el(entry, "ISDEEMEDPOSITIVE", "No")
            _el(entry, "RATE", f"{rate_per_unit(line.taxable_paise, qty)}/{unit}")
            _el(entry, "AMOUNT", rupees(line.taxable_paise))
            _el(entry, "ACTUALQTY", f"{qty} {unit}")
            _el(entry, "BILLEDQTY", f"{qty} {unit}")
            allocation = _el(entry, "ACCOUNTINGALLOCATIONS.LIST")
            _el(allocation, "LEDGERNAME", ledgers.sales_for(line.gst_bp))
            _el(allocation, "ISDEEMEDPOSITIVE", "No")
            _el(allocation, "AMOUNT", rupees(line.taxable_paise))

        amounts = voucher_amounts(invoice)
        party_entry = _ledger_entry(voucher, party, amounts["party"], party=True)
        bill = _el(party_entry, "BILLALLOCATIONS.LIST")
        _el(bill, "NAME", invoice.invoice_id)
        _el(bill, "BILLTYPE", "New Ref")
        if customer is not None and customer.credit_days:
            _el(bill, "BILLCREDITPERIOD", f"{customer.credit_days} Days")
        _el(bill, "AMOUNT", rupees(amounts["party"]))
        for key in ("cgst", "sgst", "igst"):
            if amounts[key]:
                _ledger_entry(voucher, getattr(ledgers, key), amounts[key])
        if amounts["round_off"]:
            _ledger_entry(voucher, ledgers.round_off, amounts["round_off"])
    return _serialise(root)


def _gst_details(parent: ET.Element, hsn: str, gst_bp: int) -> None:
    details = _el(parent, "GSTDETAILS.LIST")
    _el(details, "APPLICABLEFROM", GST_START)
    _el(details, "CALCULATIONTYPE", "On Value")
    _el(details, "HSNCODE", hsn)
    _el(details, "TAXABILITY", "Taxable" if gst_bp else "Nil Rated")
    statewise = _el(details, "STATEWISEDETAILS.LIST")
    _el(statewise, "STATENAME", "Any")
    half = gst_bp // 2
    for head, rate in (
        ("Central Tax", half),
        ("State Tax", gst_bp - half),
        ("Integrated Tax", gst_bp),
    ):
        rates = _el(statewise, "RATEDETAILS.LIST")
        _el(rates, "GSTRATEDUTYHEAD", head)
        _el(rates, "GSTRATEVALUATIONTYPE", "Based on Value")
        _el(rates, "GSTRATE", gst_rate(rate))


def masters_xml(
    customers: Iterable[Customer],
    catalogue: Catalogue,
    *,
    ledgers: TallyLedgers | None = None,
    company: str | None = None,
) -> bytes:
    """Units, stock groups, stock items, party, sales and tax ledgers for a fresh Tally company.

    Import this once before the first voucher file, so every name a voucher uses exists.
    """
    ledgers = ledgers or TallyLedgers()
    customers = list(customers)
    parties = party_names(customers)
    items = item_names(catalogue)
    root, request = _envelope("All Masters", company)

    def message() -> ET.Element:
        return _el(request, "TALLYMESSAGE", **{"xmlns:UDF": "TallyUDF"})

    unit = _el(message(), "UNIT", NAME=PIECES_UNIT, ACTION="Create")
    _el(unit, "NAME", PIECES_UNIT)
    _el(unit, "ORIGINALNAME", "Pieces")
    _el(unit, "ISSIMPLEUNIT", "Yes")
    _el(unit, "DECIMALPLACES", "0")
    _el(unit, "GSTREPUOM", "PCS-PIECES")

    def ledger(name: str, parent: str) -> ET.Element:
        node = _el(message(), "LEDGER", NAME=name, ACTION="Create")
        names = _el(node, "LANGUAGENAME.LIST")
        _el(_el(names, "NAME.LIST", TYPE="String"), "NAME", name)
        _el(node, "PARENT", parent)
        return node

    for gst_bp in sorted({sku.gst_bp for sku in catalogue.skus}):
        node = ledger(ledgers.sales_for(gst_bp), "Sales Accounts")
        _el(node, "AFFECTSSTOCK", "Yes")
        _el(node, "GSTAPPLICABLE", "Applicable")
        _el(node, "GSTTYPEOFSUPPLY", "Goods")
    for key, head in (("cgst", "Central Tax"), ("sgst", "State Tax"), ("igst", "Integrated Tax")):
        node = ledger(getattr(ledgers, key), "Duties & Taxes")
        _el(node, "TAXTYPE", "GST")
        _el(node, "GSTDUTYHEAD", head)
    ledger(ledgers.round_off, "Indirect Expenses")

    for customer in customers:
        name = parties[customer.customer_id]
        node = ledger(name, ledgers.party_group)
        _el(node, "ISBILLWISEON", "Yes")
        if customer.credit_days:
            _el(node, "BILLCREDITPERIOD", f"{customer.credit_days} Days")
        mailing = _el(node, "MAILINGNAME.LIST", TYPE="String")
        _el(mailing, "MAILINGNAME", customer.shop_name)
        address = _el(node, "ADDRESS.LIST", TYPE="String")
        _el(address, "ADDRESS", customer.area)
        _el(node, "LEDSTATENAME", state_name(customer.gst_state_code))
        _el(node, "COUNTRYNAME", "India")
        _el(node, "GSTREGISTRATIONTYPE", "Regular" if customer.gstin else "Unregistered/Consumer")
        if customer.gstin:
            _el(node, "PARTYGSTIN", customer.gstin)
        if customer.contact_name:
            _el(node, "LEDGERCONTACT", customer.contact_name)

    for category in sorted({clean_text(sku.category) for sku in catalogue.skus}):
        group = _el(message(), "STOCKGROUP", NAME=category, ACTION="Create")
        _el(_el(_el(group, "LANGUAGENAME.LIST"), "NAME.LIST", TYPE="String"), "NAME", category)
        _el(group, "ISADDABLE", "Yes")

    for sku in catalogue.skus:
        name = items[sku.sku_id]
        node = _el(message(), "STOCKITEM", NAME=name, ACTION="Create")
        _el(_el(_el(node, "LANGUAGENAME.LIST"), "NAME.LIST", TYPE="String"), "NAME", name)
        _el(node, "PARENT", sku.category)
        _el(node, "BASEUNITS", PIECES_UNIT)
        _el(node, "GSTAPPLICABLE", "Applicable")
        _el(node, "GSTTYPEOFSUPPLY", "Goods")
        _gst_details(node, sku.hsn, sku.gst_bp)
    return _serialise(root)
