"""UPI_VPA and UPI_PAYEE_NAME: the approval confirmation gains a upi:// link for the stored
invoice balance, which the commitment checker accepts; with either unset nothing is added."""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pdfplumber
import pytest

from tests.app.support import button_for, inbound
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.app.upi import amount_text, configured, upi_link
from thokdesk.config import Settings
from thokdesk.domain.world import World

SHOP = "919999900024"
OWNER = "919000000999"
TEST_VPA = "test-only@testpsp"  # a test fixture, never shipped as a default


class StubWhatsApp:
    def close(self) -> None:
        pass


@pytest.fixture
def make(settings: Settings, world: World, tmp_path: Path) -> Iterator[Callable[..., Runtime]]:
    built: list[Runtime] = []

    def build(**overrides: Any) -> Runtime:
        values = {"owner_wa_id": OWNER, "media_dir": str(tmp_path / "media"), **overrides}
        rt = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
        rt.pipeline.outbox.whatsapp = StubWhatsApp()  # type: ignore[union-attr,assignment]
        rt.pipeline.outbox.send = lambda *a, **k: "wamid.test"  # type: ignore[union-attr,method-assign]
        built.append(rt)
        return rt

    yield build
    for rt in built:
        rt.store.close()


def approve(rt: Runtime) -> Any:
    text = "lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti"
    readback = rt.pipeline.handle(inbound(SHOP, text, channel="whatsapp"))
    confirmed = rt.pipeline.handle(
        inbound(SHOP, button=button_for(readback, SHOP), channel="whatsapp")
    )
    approved = rt.pipeline.handle(
        inbound(OWNER, button=button_for(confirmed, OWNER), channel="whatsapp")
    )
    return next(r for r in approved if r.message.kind == "confirmation")


def test_defaults_add_nothing(make: Callable[..., Runtime]) -> None:
    rt = make()
    assert not configured(rt.settings)
    confirmation = approve(rt)
    assert confirmation.released and "upi://" not in confirmation.message.text


def test_both_settings_are_needed(make: Callable[..., Runtime]) -> None:
    confirmation = approve(make(upi_vpa=TEST_VPA))
    assert "upi://" not in confirmation.message.text


def test_the_link_carries_the_invoice_balance_and_passes_the_gate(
    make: Callable[..., Runtime],
) -> None:
    rt = make(upi_vpa=TEST_VPA, upi_payee_name="Test Payee")
    confirmation = approve(rt)
    assert confirmation.released and not confirmation.violations
    line = next(x for x in confirmation.message.text.splitlines() if "upi://" in x)
    query = parse_qs(urlparse(line.split(": ", 1)[1]).query)
    shop = rt.world.customer_by_wa_id(SHOP)
    assert shop is not None
    [invoice] = [
        i
        for i in rt.store.list_invoices(customer_id=shop.customer_id)
        if i.order_id == confirmation.message.order_id
    ]
    assert query == {
        "pa": [TEST_VPA],
        "pn": ["Test Payee"],
        "am": [amount_text(invoice.outstanding_paise)],
        "cu": ["INR"],
        "tn": [invoice.invoice_id],
    }
    assert upi_link(rt.settings, invoice) in line


def test_amount_text_has_two_decimals() -> None:
    assert amount_text(432200) == "4322.00"
    assert amount_text(218950) == "2189.50"
    assert amount_text(5) == "0.05"


def test_the_invoice_pdf_gains_a_qr(make: Callable[..., Runtime]) -> None:
    rt = make(upi_vpa=TEST_VPA, upi_payee_name="Test Payee", invoice_pdf_replies=True)
    confirmation = approve(rt).message
    data = Path(confirmation.document_path or "").read_bytes()
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        page = pdf.pages[0]
        assert "Pay by UPI" in (page.extract_text() or "") and page.images
