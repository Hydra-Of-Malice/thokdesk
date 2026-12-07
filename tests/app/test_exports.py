"""Billing exports through the app: approve real orders, then download Tally XML and CSV."""

from __future__ import annotations

import csv
import io
import xml.etree.ElementTree as ET  # parses only XML this app generated in the test
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal

from tests.app.support import WebClient
from tests.app.test_ledger import _approve
from tests.app.test_routes import confirmed_order
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime
from thokdesk.domain.enums import OrderStatus
from thokdesk.domain.orders import Order
from thokdesk.orders import transition

TALLY = "/api/v1/exports/tally.xml"
CSV = "/api/v1/exports/invoices.csv"


def _vouchers(body: bytes) -> list[ET.Element]:
    return ET.fromstring(body).findall("BODY/IMPORTDATA/REQUESTDATA/TALLYMESSAGE/VOUCHER")


def _postings(voucher: ET.Element) -> list[Decimal]:
    nodes = voucher.findall("LEDGERENTRIES.LIST") + voucher.findall(
        "ALLINVENTORYENTRIES.LIST/ACCOUNTINGALLOCATIONS.LIST"
    )
    return [Decimal(node.findtext("AMOUNT") or "0") for node in nodes]


def _csv_rows(body: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))


def _approved(runtime: Runtime) -> Order:
    return _approve(runtime, confirmed_order(runtime))


def test_approved_order_exports_once_per_format(client: WebClient, runtime: Runtime) -> None:
    """Approve through the app; the next export holds its invoice and the one after is empty."""
    order = _approved(runtime)
    invoice_id = f"INV-{order.order_id}"
    shop = runtime.world.customer(order.customer_id)
    before = client.get("/api/v1/exports/batches").json()
    assert before["pending"] == {"tally": 1, "csv": 1}
    assert before["batches"] == []

    first = client.get(TALLY)
    assert first.status_code == 200, first.text
    assert first.headers["content-type"].startswith("application/xml")
    assert "attachment" in first.headers["content-disposition"]
    assert first.headers["x-export-count"] == "1"
    batch_id = first.headers["x-export-batch"]
    (voucher,) = _vouchers(first.content)  # seed opening balances are never exported
    assert voucher.findtext("VOUCHERNUMBER") == invoice_id
    assert voucher.findtext("REFERENCE") == order.order_id
    assert voucher.findtext("PARTYLEDGERNAME") == shop.shop_name
    assert voucher.findtext("DATE") == runtime.world.today.strftime("%Y%m%d")
    assert sum(_postings(voucher)) == 0
    party = voucher.find("LEDGERENTRIES.LIST")
    assert party is not None
    assert Decimal(party.findtext("AMOUNT") or "") == -Decimal(order.subtotal_paise) / 100
    assert len(voucher.findall("ALLINVENTORYENTRIES.LIST")) == len(
        runtime.store.get_invoice(invoice_id).lines
    )

    again = client.get(TALLY)
    assert again.status_code == 200
    assert again.headers["x-export-count"] == "0"
    assert "x-export-batch" not in again.headers
    assert _vouchers(again.content) == []

    # The CSV is tracked on its own, so the same invoice still goes out once there.
    rows = _csv_rows(client.get(CSV).content)
    assert {row["invoice_number"] for row in rows} == {invoice_id}
    assert sum(Decimal(row["line_total"]) for row in rows) == Decimal(order.subtotal_paise) / 100
    assert (
        sum(Decimal(row[key]) for row in rows for key in ("taxable_value", "cgst", "sgst", "igst"))
        == Decimal(order.subtotal_paise) / 100
    )
    assert _csv_rows(client.get(CSV).content) == []

    redo = client.get(TALLY, params={"include_exported": "true"})
    assert [v.findtext("VOUCHERNUMBER") for v in _vouchers(redo.content)] == [invoice_id]
    assert redo.headers["x-export-batch"] != batch_id

    exported = [e for e in runtime.store.audit_log() if e["event"] == "invoices_exported"]
    assert [(e["payload"]["target"], e["payload"]["count"]) for e in exported] == [
        ("tally", 1),
        ("csv", 1),
        ("tally", 1),
    ]
    assert exported[0]["payload"]["invoice_ids"] == [invoice_id]
    assert exported[0]["payload"]["amount_paise"] == order.subtotal_paise
    assert exported[2]["payload"]["previously_exported"] == [invoice_id]
    assert runtime.store.verify_audit_chain()

    status = client.get("/api/v1/exports/batches").json()
    assert status["pending"] == {"tally": 0, "csv": 0}
    assert [b["target"] for b in status["batches"]] == ["tally", "csv", "tally"]
    assert status["batches"][-1]["batch_id"] == batch_id
    assert status["batches"][0]["amount"]["paise"] == order.subtotal_paise
    assert status["batches"][0]["filters"]["include_exported"] is True
    created = datetime.fromisoformat(status["batches"][0]["created_at"])
    assert created.utcoffset() == timedelta(0)


def test_filters_dates_and_shop(client: WebClient, runtime: Runtime) -> None:
    order = _approved(runtime)
    today = runtime.world.today
    later = {"from": (today + timedelta(days=1)).isoformat()}
    assert _vouchers(client.get(TALLY, params=later).content) == []
    other = next(c for c in runtime.world.customers if c.customer_id != order.customer_id)
    assert _vouchers(client.get(TALLY, params={"customer_id": other.customer_id}).content) == []
    assert client.get(TALLY, params={"customer_id": "nobody"}).status_code == 404
    backwards = {"from": today.isoformat(), "to": (today - timedelta(days=1)).isoformat()}
    assert client.get(TALLY, params=backwards).status_code == 422
    assert client.get(TALLY, params={"from": "07-12-2026"}).status_code == 422
    # None of the filtered-out requests used the invoice up.
    window = {"from": today.isoformat(), "to": today.isoformat(), "customer_id": order.customer_id}
    found = _vouchers(client.get(TALLY, params=window).content)
    assert [v.findtext("VOUCHERNUMBER") for v in found] == [f"INV-{order.order_id}"]


def test_voided_invoices_are_left_out_and_flagged(client: WebClient, runtime: Runtime) -> None:
    order = _approved(runtime)
    assert len(_vouchers(client.get(TALLY).content)) == 1
    runtime.store.save_order(transition(order, OrderStatus.CANCELLED))
    assert runtime.store.get_invoice(f"INV-{order.order_id}").voided
    assert _vouchers(client.get(TALLY, params={"include_exported": "true"}).content) == []
    status = client.get("/api/v1/exports/batches").json()
    assert status["pending"] == {"tally": 0, "csv": 0}
    assert status["voided_after_export"] == [
        {
            "target": "tally",
            "invoice_id": f"INV-{order.order_id}",
            "batch_id": status["batches"][0]["batch_id"],
        }
    ]


def test_concurrent_exports_never_share_an_invoice(client: WebClient, runtime: Runtime) -> None:
    _approved(runtime)
    with ThreadPoolExecutor(max_workers=4) as pool:
        bodies = list(pool.map(lambda _: client.get(TALLY).content, range(4)))
    numbers = [v.findtext("VOUCHERNUMBER") for body in bodies for v in _vouchers(body)]
    assert len(numbers) == 1


def test_masters_list_every_shop_and_item(client: WebClient, runtime: Runtime) -> None:
    response = client.get("/api/v1/exports/tally-masters.xml")
    assert response.status_code == 200
    root = ET.fromstring(response.content)
    messages = root.findall("BODY/IMPORTDATA/REQUESTDATA/TALLYMESSAGE")
    ledgers = {node.get("NAME") for m in messages for node in m.findall("LEDGER")}
    items = {node.get("NAME") for m in messages for node in m.findall("STOCKITEM")}
    assert {c.shop_name for c in runtime.world.customers} <= ledgers
    assert {"CGST", "SGST", "IGST", "Round Off", "Sales GST 18%"} <= ledgers
    assert items == {s.name for s in runtime.world.catalogue.skus}
    assert not any(e["event"] == "invoices_exported" for e in runtime.store.audit_log())


def test_shop_gstin_and_ledger_settings_reach_the_export(
    client: WebClient, runtime: Runtime
) -> None:
    order = _approved(runtime)
    path = f"/api/v1/customers/{order.customer_id}"
    patched = client.patch(path, json={"gstin": "07ABCDE1234F1Z5"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["gstin"] == "07ABCDE1234F1Z5"
    assert client.patch(path, json={"gstin": "nope"}).status_code == 422
    runtime.settings = runtime.settings.model_copy(
        update={"tally_cgst_ledger": "Output CGST 9%", "tally_company": "Lakshmi & Co"}
    )
    root = ET.fromstring(client.get(TALLY).content)
    assert root.findtext(".//SVCURRENTCOMPANY") == "Lakshmi & Co"
    assert root.findtext(".//VOUCHER/PARTYGSTIN") == "07ABCDE1234F1Z5"
    ledgers = {node.findtext("LEDGERNAME") for node in root.iter("LEDGERENTRIES.LIST")}
    assert "Output CGST 9%" in ledgers

    cleared = client.patch(path, json={"gstin": None})
    assert cleared.json()["gstin"] is None
    updates = [e for e in runtime.store.audit_log() if e["event"] == "customer_updated"]
    assert [e["payload"]["changed"] for e in updates] == [["gstin"], ["gstin"]]
    assert updates[-1]["payload"]["old"] == {"gstin": "07ABCDE1234F1Z5"}
    assert updates[-1]["payload"]["new"] == {"gstin": None}


def test_exports_require_owner(runtime: Runtime) -> None:
    guarded = runtime.settings.model_copy(update={"owner_dashboard_token": "export-secret"})
    with WebClient(create_app(guarded, runtime=runtime)) as web:
        for path in (TALLY, CSV, "/api/v1/exports/tally-masters.xml", "/api/v1/exports/batches"):
            assert web.get(path).status_code == 401
        auth = {"Authorization": "Bearer export-secret"}
        assert web.get("/api/v1/exports/batches", headers=auth).status_code == 200
