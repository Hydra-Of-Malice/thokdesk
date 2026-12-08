"""INVOICE_PDF_REPLIES: the approved order's stored invoice goes to the shop as a PDF, built
only from the invoice record; nothing is attached when the setting is off."""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pdfplumber
import pytest

from tests.app.support import button_for, inbound
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings
from thokdesk.domain.messages import GateResult
from thokdesk.domain.world import World
from thokdesk.exports.invoice_pdf import invoice_pdf, rupees

SHOP = "919999900024"
OWNER = "919000000999"


class StubWhatsApp:
    def close(self) -> None:
        pass


@pytest.fixture
def make(settings: Settings, world: World, tmp_path: Path) -> Iterator[Callable[..., Runtime]]:
    built: list[Runtime] = []

    def build(**overrides: Any) -> Runtime:
        values = {
            "invoice_pdf_replies": True,
            "owner_wa_id": OWNER,
            "media_dir": str(tmp_path / "media"),
            **overrides,
        }
        rt = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
        rt.pipeline.outbox.whatsapp = StubWhatsApp()  # type: ignore[union-attr,assignment]
        rt.pipeline.outbox.send = lambda *a, **k: "wamid.test"  # type: ignore[union-attr,method-assign]
        built.append(rt)
        return rt

    yield build
    for rt in built:
        rt.store.close()


def approve(rt: Runtime, text: str = "lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti") -> Any:
    readback = rt.pipeline.handle(inbound(SHOP, text, channel="whatsapp"))
    confirmed = rt.pipeline.handle(
        inbound(SHOP, button=button_for(readback, SHOP), channel="whatsapp")
    )
    approved = rt.pipeline.handle(
        inbound(OWNER, button=button_for(confirmed, OWNER), channel="whatsapp")
    )
    return next(r for r in approved if r.message.kind == "confirmation")


def pdf_text(data: bytes) -> str:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def test_the_pdf_carries_the_stored_invoice_figures(make: Callable[..., Runtime]) -> None:
    rt = make()
    confirmation: GateResult = approve(rt)
    shop = rt.world.customer_by_wa_id(SHOP)
    assert shop is not None
    order_id = confirmation.message.order_id
    [invoice] = [
        i for i in rt.store.list_invoices(customer_id=shop.customer_id) if i.order_id == order_id
    ]
    data = invoice_pdf(invoice, distributor=rt.world.distributor_name, shop=shop)
    assert data.startswith(b"%PDF")
    text = pdf_text(data)
    assert "Synthetic demo invoice" in text  # the seed distributor is synthetic
    assert invoice.invoice_id in text and shop.shop_name in text
    assert rupees(invoice.amount_paise) in text
    assert "?" not in text  # the ₹ in pack names is spelled out, not dropped
    for line in invoice.lines:
        assert rupees(line.total_paise) in text and line.hsn in text
    assert confirmation.released


def test_the_confirmation_attaches_the_pdf(make: Callable[..., Runtime]) -> None:
    confirmation = approve(make()).message
    assert confirmation.document_name and confirmation.document_name.endswith(".pdf")
    assert Path(confirmation.document_path or "").read_bytes().startswith(b"%PDF")


def test_nothing_is_attached_when_the_setting_is_off(make: Callable[..., Runtime]) -> None:
    confirmation = approve(make(invoice_pdf_replies=False)).message
    assert confirmation.document_path is None


def test_twilio_gets_a_link_instead(make: Callable[..., Runtime]) -> None:
    rt = make(public_base_url="https://desk.example")
    rt.pipeline.settings = rt.settings.model_copy(update={"whatsapp_provider": "twilio"})
    confirmation = approve(rt).message
    assert confirmation.document_path is None
    assert "https://desk.example/console/orders/TD-" in confirmation.text
