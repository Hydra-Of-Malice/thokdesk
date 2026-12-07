"""Tally XML, masters and CSV exports built from hand-made invoices (no database)."""

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET  # parses only XML these tests generated themselves
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from thokdesk.data import load_world
from thokdesk.domain import Catalogue, Customer
from thokdesk.domain.world import World
from thokdesk.exports import (
    CSV_COLUMNS,
    TallyLedgers,
    invoices_csv,
    masters_xml,
    voucher_amounts,
    vouchers_xml,
)
from thokdesk.orders.ledger import TaxInvoice, TaxLine
from thokdesk.pricing.money import BASIS_POINTS, round_half_up_div

SEED_DIR = Path(__file__).resolve().parents[2] / "data" / "seed"
TRICKY = 'Gupta & Sons <Kirana> "Best"\x01'
TAX_LEDGERS = {"CGST", "SGST", "IGST"}


@pytest.fixture(scope="module")
def world() -> World:
    return load_world(SEED_DIR)


def _line(world: World, line_no: int, sku_index: int, qty: int, gross: int, *, local: bool):
    """A TaxLine split exactly the way ledger._tax_lines splits a filled line."""
    sku = world.catalogue.skus[sku_index]
    tax = round_half_up_div(gross * sku.gst_bp, BASIS_POINTS + sku.gst_bp)
    cgst = tax // 2 if local else 0
    return TaxLine(
        line_no=line_no,
        sku_id=sku.sku_id,
        description=sku.name,
        hsn=sku.hsn,
        unit="case",
        quantity=qty,
        gst_bp=sku.gst_bp,
        unit_price_paise=gross // qty,
        taxable_paise=gross - tax,
        cgst_paise=cgst,
        sgst_paise=tax - cgst if local else 0,
        igst_paise=0 if local else tax,
        total_paise=gross,
    )


def _invoice(world: World, customer: Customer, number: str, grosses: list[int]) -> TaxInvoice:
    local = customer.gst_state_code == "07"
    rates = sorted({s.gst_bp for s in world.catalogue.skus})
    indexes = [
        next(i for i, s in enumerate(world.catalogue.skus) if s.gst_bp == rate) for rate in rates
    ]
    lines = [
        _line(world, n + 1, indexes[n % len(indexes)], n + 1, gross, local=local)
        for n, gross in enumerate(grosses)
    ]
    return TaxInvoice(
        invoice_id=number,
        order_id=f"ORD-{number}",
        customer_id=customer.customer_id,
        issued_on=date(2026, 12, 7),
        due_on=date(2026, 12, 21),
        amount_paise=sum(line.total_paise for line in lines),
        gst_state_code=customer.gst_state_code,
        lines=lines,
    )


def _shops(world: World) -> tuple[Customer, Customer]:
    delhi = next(c for c in world.customers if c.gst_state_code == "07")
    other = next(c for c in world.customers if c.gst_state_code != "07")
    return (
        delhi.model_copy(update={"shop_name": TRICKY, "gstin": "07ABCDE1234F1Z5"}),
        other,
    )


def _amount(node: ET.Element) -> Decimal:
    return Decimal(node.findtext("AMOUNT") or "0")


def _vouchers(xml: bytes) -> list[ET.Element]:
    root = ET.fromstring(xml)
    assert root.tag == "ENVELOPE"
    assert root.findtext("HEADER/TALLYREQUEST") == "Import Data"
    assert root.findtext("BODY/IMPORTDATA/REQUESTDESC/REPORTNAME") == "Vouchers"
    return root.findall("BODY/IMPORTDATA/REQUESTDATA/TALLYMESSAGE/VOUCHER")


def _postings(voucher: ET.Element) -> list[tuple[str, Decimal, str]]:
    """Every ledger posting in a voucher: (ledger, signed amount, ISDEEMEDPOSITIVE)."""
    found = [
        (node.findtext("LEDGERNAME") or "", _amount(node), node.findtext("ISDEEMEDPOSITIVE") or "")
        for node in voucher.findall("LEDGERENTRIES.LIST")
    ]
    found += [
        (node.findtext("LEDGERNAME") or "", _amount(node), node.findtext("ISDEEMEDPOSITIVE") or "")
        for node in voucher.findall("ALLINVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST")
    ]
    return found


def test_vouchers_are_well_formed_and_balance(world: World) -> None:
    delhi, other = _shops(world)
    invoices = [
        _invoice(world, delhi, "INV-A", [123_457, 98_765, 50_001, 7]),
        _invoice(world, other, "INV-B", [333_333, 1_001]),
    ]
    customers = {c.customer_id: c for c in (delhi, other)}
    vouchers = _vouchers(vouchers_xml(invoices, customers, world.catalogue))

    assert [v.findtext("VOUCHERNUMBER") for v in vouchers] == ["INV-A", "INV-B"]
    for voucher, invoice in zip(vouchers, invoices, strict=True):
        assert voucher.get("VCHTYPE") == "Sales"
        assert voucher.findtext("VOUCHERTYPENAME") == "Sales"
        assert voucher.findtext("DATE") == "20261207"
        postings = _postings(voucher)
        assert sum(amount for _, amount, _ in postings) == 0  # debits equal credits
        for _, amount, deemed in postings:
            assert deemed == ("Yes" if amount < 0 else "No")
        party = voucher.find("LEDGERENTRIES.LIST")
        assert party is not None
        assert party.findtext("ISDEEMEDPOSITIVE") == "Yes"
        assert _amount(party) == -Decimal(invoice.amount_paise) / 100
        assert party.findtext("BILLALLOCATIONS.LIST/NAME") == invoice.invoice_id
        assert voucher_amounts(invoice)["round_off"] == 0
        entries = voucher.findall("ALLINVENTORYENTRIES.LIST")
        assert len(entries) == len(invoice.lines)
        for entry, line in zip(entries, invoice.lines, strict=True):
            assert _amount(entry) == Decimal(line.taxable_paise) / 100
            qty = entry.findtext("ACTUALQTY") or ""
            assert qty == entry.findtext("BILLEDQTY")
            assert qty.endswith(" Pcs")
            assert (entry.findtext("RATE") or "").endswith("/Pcs")


def test_intra_state_splits_cgst_and_sgst_and_inter_state_uses_igst(world: World) -> None:
    delhi, other = _shops(world)
    local = _invoice(world, delhi, "INV-L", [118_000, 10_501])
    remote = _invoice(world, other, "INV-R", [118_000, 10_501])
    customers = {c.customer_id: c for c in (delhi, other)}
    first, second = _vouchers(vouchers_xml([local, remote], customers, world.catalogue))

    def ledgers(voucher: ET.Element) -> dict[str, Decimal]:
        return {name: amount for name, amount, _ in _postings(voucher) if name in TAX_LEDGERS}

    tax = sum(line.cgst_paise + line.sgst_paise for line in local.lines)
    assert ledgers(first) == {
        "CGST": Decimal(sum(line.cgst_paise for line in local.lines)) / 100,
        "SGST": Decimal(sum(line.sgst_paise for line in local.lines)) / 100,
    }
    assert sum(ledgers(first).values()) == Decimal(tax) / 100
    for line in local.lines:
        assert line.sgst_paise - line.cgst_paise in (0, 1)  # SGST takes the odd paisa
    assert ledgers(second) == {"IGST": Decimal(tax) / 100}
    assert first.findtext("PLACEOFSUPPLY") == "Delhi"
    assert second.findtext("PLACEOFSUPPLY") == "Uttar Pradesh"


def test_each_gst_rate_posts_to_its_own_sales_ledger(world: World) -> None:
    delhi, _ = _shops(world)
    invoice = _invoice(world, delhi, "INV-R", [10_000, 20_000, 30_000, 40_000])
    voucher = _vouchers(vouchers_xml([invoice], {delhi.customer_id: delhi}, world.catalogue))[0]
    names = [
        node.findtext("LEDGERNAME")
        for node in voucher.findall("ALLINVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST")
    ]
    assert names == ["Sales GST 0%", "Sales GST 5%", "Sales GST 18%", "Sales GST 40%"]


def test_round_off_balances_a_total_that_differs_from_the_lines(world: World) -> None:
    delhi, _ = _shops(world)
    invoice = _invoice(world, delhi, "INV-X", [10_049])
    rounded = invoice.model_copy(update={"amount_paise": 10_100})
    voucher = _vouchers(vouchers_xml([rounded], {delhi.customer_id: delhi}, world.catalogue))[0]
    postings = _postings(voucher)
    assert ("Round Off", Decimal("0.51"), "No") in postings
    assert sum(amount for _, amount, _ in postings) == 0


def test_names_are_escaped_and_ledgers_configurable(world: World) -> None:
    delhi, other = _shops(world)
    invoice = _invoice(world, delhi, "INV-&<1>", [59_000, 59_000, 59_000])
    ledgers = TallyLedgers(sales="Sales @ {rate}% & Co", cgst="Output CGST", sgst="Output SGST")
    xml = vouchers_xml(
        [invoice],
        {delhi.customer_id: delhi, other.customer_id: other},
        world.catalogue,
        ledgers=ledgers,
        company="Lakshmi & Sons <Delhi>",
    )
    assert b"Gupta &amp; Sons &lt;Kirana&gt;" in xml
    assert b"\x01" not in xml
    root = ET.fromstring(xml)
    assert root.findtext(".//SVCURRENTCOMPANY") == "Lakshmi & Sons <Delhi>"
    voucher = root.find(".//VOUCHER")
    assert voucher is not None
    assert voucher.findtext("PARTYLEDGERNAME") == 'Gupta & Sons <Kirana> "Best"'
    assert voucher.findtext("VOUCHERNUMBER") == "INV-&<1>"
    assert voucher.findtext("PARTYGSTIN") == "07ABCDE1234F1Z5"
    names = {name for name, _, _ in _postings(voucher)}
    assert {"Output CGST", "Output SGST"} <= names
    assert any(name.startswith("Sales @ ") and name.endswith("% & Co") for name in names)


def test_duplicate_names_get_unique_ledgers(world: World) -> None:
    delhi, other = _shops(world)
    twin = other.model_copy(update={"shop_name": delhi.shop_name})
    customers = {delhi.customer_id: delhi, twin.customer_id: twin}
    invoices = [_invoice(world, delhi, "INV-1", [5_000]), _invoice(world, twin, "INV-2", [5_000])]
    vouchers = _vouchers(vouchers_xml(invoices, customers, world.catalogue))
    parties = [v.findtext("PARTYLEDGERNAME") for v in vouchers]
    assert len(set(parties)) == 2
    assert parties[1] == f'Gupta & Sons <Kirana> "Best" ({twin.customer_id})'


def test_masters_cover_every_name_the_vouchers_use(world: World) -> None:
    delhi, other = _shops(world)
    customers = [delhi, other, *world.customers[2:]]
    lookup = {c.customer_id: c for c in customers}
    invoices = [
        _invoice(world, delhi, "INV-A", [10_000, 20_000, 30_000, 40_000]),
        _invoice(world, other, "INV-B", [12_345]),
    ]
    root = ET.fromstring(masters_xml(customers, world.catalogue))
    assert root.findtext("BODY/IMPORTDATA/REQUESTDESC/REPORTNAME") == "All Masters"
    messages = root.findall("BODY/IMPORTDATA/REQUESTDATA/TALLYMESSAGE")
    ledgers = {node.get("NAME"): node for m in messages for node in m.findall("LEDGER")}
    items = {node.get("NAME"): node for m in messages for node in m.findall("STOCKITEM")}
    assert len(items) == len(world.catalogue.skus)
    assert ledgers[delhi.shop_name.replace("\x01", "")].findtext("PARENT") == "Sundry Debtors"
    assert ledgers["CGST"].findtext("GSTDUTYHEAD") == "Central Tax"
    assert ledgers["IGST"].findtext("PARENT") == "Duties & Taxes"
    sample = items[world.catalogue.skus[0].name]
    assert sample.findtext("BASEUNITS") == "Pcs"
    assert sample.findtext("GSTDETAILS.LIST/HSNCODE") == world.catalogue.skus[0].hsn

    for voucher in _vouchers(vouchers_xml(invoices, lookup, world.catalogue)):
        for name, _, _ in _postings(voucher):
            assert name in ledgers or name == "Round Off", name
        for entry in voucher.findall("ALLINVENTORYENTRIES.LIST"):
            assert entry.findtext("STOCKITEMNAME") in items


def _rows(data: bytes) -> list[dict[str, str]]:
    assert data.startswith(b"\xef\xbb\xbf")
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    assert tuple(reader.fieldnames or ()) == CSV_COLUMNS
    return list(reader)


def test_csv_columns_sum_to_invoice_totals(world: World) -> None:
    delhi, other = _shops(world)
    invoices = [
        _invoice(world, delhi, "INV-A", [123_457, 98_765, 50_001]),
        _invoice(world, other, "INV-B", [333_333, 1_001]),
    ]
    rows = _rows(
        invoices_csv(invoices, {c.customer_id: c for c in (delhi, other)}, world.catalogue)
    )
    assert len(rows) == 5
    for invoice in invoices:
        mine = [r for r in rows if r["invoice_number"] == invoice.invoice_id]
        total = Decimal(invoice.amount_paise) / 100
        assert {Decimal(r["invoice_total"]) for r in mine} == {total}
        assert sum(Decimal(r["line_total"]) for r in mine) == total
        assert (
            sum(Decimal(r[key]) for r in mine for key in ("taxable_value", "cgst", "sgst", "igst"))
            == total
        )
    assert {r["supply_type"] for r in rows if r["invoice_number"] == "INV-B"} == {"inter-state"}
    assert rows[0]["party_gstin"] == "07ABCDE1234F1Z5"
    assert rows[0]["place_of_supply"] == "07-Delhi"
    assert rows[0]["party_name"] == 'Gupta & Sons <Kirana> "Best"'


def test_csv_neutralises_formula_cells(world: World) -> None:
    delhi, _ = _shops(world)
    shop = delhi.model_copy(update={"shop_name": '=HYPERLINK("http://x")'})
    invoice = _invoice(world, shop, "INV-F", [1_000])
    rows = _rows(invoices_csv([invoice], {shop.customer_id: shop}, world.catalogue))
    assert rows[0]["party_name"] == '\'=HYPERLINK("http://x")'


def test_no_invoices_give_empty_but_valid_documents(world: World) -> None:
    assert _vouchers(vouchers_xml([], {}, Catalogue(skus=[]))) == []
    assert _rows(invoices_csv([], {}, world.catalogue)) == []
