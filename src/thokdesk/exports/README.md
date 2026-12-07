# `thokdesk.exports`: approved GST invoices for Tally, Marg, Busy or Excel

Indian distributors keep their books in Tally Prime or Marg. Without an export the clerk would type every approved order into the billing software a second time. This module turns the invoices that approval issues (`orders.ledger.TaxInvoice`, with a GST split per line) into files those programs import.

The functions are pure. They take invoices, customers and the catalogue and return bytes, using integer paise and no floats, so the same invoices always give the same file. Which invoices go into a file, and the record of what was already exported, live in `thokdesk.orders.exports` (see "Export batches" below).

## Public API

```python
from thokdesk.exports import (
    vouchers_xml,  # (invoices, customers_by_id, catalogue, *, ledgers=None, company=None) -> bytes
    masters_xml,  # (customers, catalogue, *, ledgers=None, company=None) -> bytes
    invoices_csv,  # (invoices, customers_by_id, catalogue) -> bytes (UTF-8 with BOM)
    voucher_amounts,  # (invoice) -> {"party", "sales", "cgst", "sgst", "igst", "round_off"} in paise
    TallyLedgers,  # ledger names; defaults below
    CSV_COLUMNS,
)
```

## Tally Prime XML

`vouchers_xml` writes Tally's import envelope (`ENVELOPE/HEADER/TALLYREQUEST` = `Import Data`, `BODY/IMPORTDATA/REQUESTDESC` with `REPORTNAME` = `Vouchers`, then one `TALLYMESSAGE/VOUCHER` per invoice). In Tally Prime: Gateway of Tally, Import, Transactions.

Each voucher is an item invoice (`VCHTYPE` and `VOUCHERTYPENAME` Sales, `OBJVIEW` and `PERSISTEDVIEW` Invoice Voucher View):

| Element | Value |
|---|---|
| `DATE` | issue date, `YYYYMMDD` |
| `VOUCHERNUMBER` | the ThokDesk invoice number (`INV-<order id>`) |
| `REFERENCE` | the order id |
| `PARTYLEDGERNAME`, `PARTYNAME`, `BASICBUYERNAME` | the shop name |
| `PARTYGSTIN`, `GSTREGISTRATIONTYPE` | the shop's GSTIN when it has one (Regular), else Unregistered/Consumer |
| `STATENAME`, `PLACEOFSUPPLY` | the state of the shop's GST state code |
| `ALLINVENTORYENTRIES.LIST` | one per line: `STOCKITEMNAME`, `RATE` (`"2.94/Pcs"`, taxable value per piece), `AMOUNT` (taxable value), `ACTUALQTY` and `BILLEDQTY` (`"288 Pcs"`), and an `ACCOUNTINGALLOCATIONS.LIST` posting the taxable value to the sales ledger for the line's GST rate |
| `LEDGERENTRIES.LIST` | party: `ISDEEMEDPOSITIVE` Yes, `AMOUNT` minus the invoice total, with a `BILLALLOCATIONS.LIST` (New Ref, the invoice number, the shop's credit days) |
| `LEDGERENTRIES.LIST` | CGST and SGST for a Delhi shop (state 07), IGST otherwise, each the sum of the lines' tax |
| `LEDGERENTRIES.LIST` | Round Off, only when the invoice total differs from taxable value plus tax |

Signs follow Tally: a debit is a negative `AMOUNT` with `ISDEEMEDPOSITIVE` Yes, a credit a positive `AMOUNT` with `ISDEEMEDPOSITIVE` No. The party debit equals the sales allocations plus the tax ledgers plus round off, to the paisa, so every voucher balances. Invoices issued by `orders.ledger` already split each line exactly (taxable + CGST + SGST or IGST = the quoted gross), so Round Off is normally absent.

The sales ledger goes inside each inventory line's `ACCOUNTINGALLOCATIONS.LIST`, not in a separate `LEDGERENTRIES.LIST`. That is how Tally stores item invoices. A second sales entry would count the sale twice.

Quantities are exported in pieces (`Pcs`, the base unit of every stock item), converted through the SKU's pack sizes. "2 case" of a 144-piece case is `288 Pcs`. A unit with no piece conversion (kg, litre) is exported as is. `RATE` is rounded to the paisa for display. Tally imports the exact `AMOUNT`.

### Masters

`masters_xml` (`REPORTNAME` = `All Masters`) creates what a fresh Tally company needs before the first voucher file. Import it once:

- the `Pcs` unit;
- one sales ledger per GST rate in the catalogue (under Sales Accounts);
- CGST, SGST and IGST (under Duties & Taxes, with the GST duty head) and Round Off (under Indirect Expenses);
- a party ledger per shop under Sundry Debtors, bill-wise, with credit period, area, state and GSTIN;
- a stock group per category and a stock item per SKU with its HSN code and GST rate.

Every name a voucher uses exists in the masters file (tested).

### Names

Tally names must be unique. When two shops (or SKUs) share a name, the id is appended to each: `Sharma General Store (C014)`. Text is escaped by `xml.etree.ElementTree` (`&`, `<`, `>`, quotes), and control characters that XML 1.0 cannot carry are removed.

Ledger names come from settings, so they can match an existing Tally company:

| Setting | Default |
|---|---|
| `TALLY_SALES_LEDGER` | `Sales GST {rate}%` (`{rate}` becomes `18`, `5`, `2.5`, `0`) |
| `TALLY_CGST_LEDGER`, `TALLY_SGST_LEDGER`, `TALLY_IGST_LEDGER` | `CGST`, `SGST`, `IGST` |
| `TALLY_ROUND_OFF_LEDGER` | `Round Off` |
| `TALLY_PARTY_GROUP` | `Sundry Debtors` |
| `TALLY_COMPANY` | empty: import into the company open in Tally (sets `SVCURRENTCOMPANY` otherwise) |

## CSV

`invoices_csv` writes one row per invoice line, for Marg, Busy, Excel or a GST return tool. The columns are `CSV_COLUMNS`:

`invoice_number, invoice_date, due_date, order_id, customer_id, party_name, party_gstin, place_of_supply (07-Delhi), supply_type (intra-state / inter-state), line_no, sku_id, item_name, hsn, quantity, unit` (as ordered), `billed_qty, billed_unit` (pieces, as in the Tally file), `rate_excl_gst` (per billed unit), `price_incl_gst` (per ordered unit), `gst_rate, taxable_value, cgst, sgst, igst, line_total, invoice_total`.

Dates are ISO (`2026-12-07`). Amounts are rupees with two decimals and no grouping. For each invoice, `line_total` adds up to `invoice_total`, and so do `taxable_value + cgst + sgst + igst`. The file starts with a UTF-8 byte order mark so Excel shows Devanagari correctly. Text cells starting with `=`, `+`, `-` or `@` get a leading apostrophe so a spreadsheet never runs them as formulas.

## Export batches

`orders.Store.export_invoices(target, filters)` chooses the invoices and records the batch in one transaction (`orders/exports.py`):

- Only invoices from approved orders that are not void. Opening balances from the seed have no lines and are never exported.
- `filters`: inclusive issue dates `issued_from` and `issued_to`, `customer_id`, and `include_exported`.
- Each target (`tally` for the XML, `csv` for the CSV) remembers what it exported. Without `include_exported`, an invoice goes to each target once, so the clerk can export daily and never import a bill twice. With it, earlier invoices are included again and listed in the batch's `previously_exported`.
- A non-empty export inserts an `export_batches` row and one `export_batch_invoices` row per invoice, and audits `invoices_exported` with the batch id, target, filters, count, amount and invoice ids. An empty export records nothing.
- Concurrent exports cannot both take the same invoice: SQLite takes the write lock first, PostgreSQL runs the transaction SERIALIZABLE and retries (tested with threads on both).

`Store.export_status()` returns recent batches, the count of invoices not yet exported per target, and exported invoices that were voided later (an approved order cancelled before dispatch). The billing software still has those. The clerk must cancel them there by hand.

The HTTP routes are in `app/routes_exports.py` (see the route table in `src/thokdesk/app/README.md`). The console's Money page has the "Export to Tally" card.

## Limitations

- Not checked against a live Tally Prime install in this repository. The structure follows Tally's documented import format. Field names Tally does not know are ignored on import.
- Quantities go to Tally in pieces. A distributor whose Tally stock items use cases as the base unit needs compound units, or a changed `quantity_of`.
- A voided invoice that was already exported is reported, not reversed: there is no credit-note export yet.
- Shops have a GSTIN only when the owner sets one (`PATCH /api/v1/customers/{id}` with `gstin`). The synthetic seed shops are unregistered.
