"""Pure pipeline helpers: reading comparison, button signing, owner routing, audit helpers."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from tests.app.support import BUTTON_SECRET, make_settings
from thokdesk.app.pipeline import (
    Pipeline,
    disputed_lines,
    entry_event,
    entry_payload,
    hash_id,
    is_own_letterhead,
)
from thokdesk.channels.buttons import verify_button
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import InputKind, Intent, Language, ReasonCode, UnitKind
from thokdesk.domain.messages import Button, OutboundMessage
from thokdesk.domain.orders import ExtractionResult, Order, OrderLineDraft

NOW = datetime(2026, 12, 3, tzinfo=UTC)


def reading(*quantities: tuple[int, UnitKind]) -> ExtractionResult:
    lines = [
        OrderLineDraft(raw_text=f"item {i}", product_text=f"item {i}", quantity=Decimal(q), unit=u)
        for i, (q, u) in enumerate(quantities)
    ]
    return ExtractionResult(intent=Intent.ORDER, language=Language.HINGLISH, lines=lines)


def bare_pipeline(**settings: Any) -> Pipeline:
    world = SimpleNamespace(customer_by_wa_id=lambda wa_id: None)
    return Pipeline(
        world, store=None, providers=None, settings=make_settings("sqlite://", **settings)
    )  # type: ignore[arg-type]


def test_disputed_lines_are_the_ones_whose_quantity_or_unit_differs() -> None:
    a = reading((2, UnitKind.CASE), (5, UnitKind.INNER))
    b = reading((2, UnitKind.CASE), (6, UnitKind.INNER))
    assert disputed_lines(a, b) == {1}
    assert disputed_lines(a, reading((2, UnitKind.CASE))) == set()  # different line counts


def test_compare_readings_fallback_flags_any_disagreement(monkeypatch: Any) -> None:
    import thokdesk.extraction as extraction

    monkeypatch.delattr(extraction, "compare_readings", raising=False)
    p = bare_pipeline()
    same = reading((2, UnitKind.CASE))
    assert p.compare_readings(same, reading((2, UnitKind.CASE))) == []
    assert p.compare_readings(same, reading((3, UnitKind.CASE))) == [ReasonCode.ASR_DISAGREEMENT]
    assert p.compare_readings(same, reading()) == [ReasonCode.ASR_DISAGREEMENT]


def test_sign_buttons_signs_placeholders_and_bare_actions() -> None:
    p = bare_pipeline()
    order = Order(
        order_id="TD-ABCDEF",
        customer_id="C001",
        input_kind=InputKind.TEXT,
        language=Language.HINGLISH,
        version=3,
        created_at=NOW,
        updated_at=NOW,
    )
    message = OutboundMessage(
        to="919999900001",
        text="?",
        language=Language.HINGLISH,
        kind="readback",
        buttons=[
            Button(id="unsigned:TD-ABCDEF:3:confirm", title="Haan"),
            Button(id="accept", title="Manzoor"),
        ],
    )
    signed = p.sign_buttons(message, order)
    taps = [verify_button(b.id, BUTTON_SECRET.encode()) for b in signed.buttons]
    assert [(t.order_id, t.version, t.action) for t in taps] == [
        ("TD-ABCDEF", 3, "confirm"),
        ("TD-ABCDEF", 3, "accept"),
    ]
    assert signed.order_version == 3
    assert p.sign_buttons(message, None).buttons == []  # nothing could honour them


def test_owner_messages_go_to_webchat_unless_whatsapp_is_fully_configured() -> None:
    p = bare_pipeline()
    assert p.owner_id == "owner"
    assert p.owner_channel("whatsapp") == "webchat"
    live = bare_pipeline(owner_wa_id="919999911111")
    live.outbox = SimpleNamespace(whatsapp_enabled=True)  # type: ignore[assignment]
    assert live.owner_channel("whatsapp") == "whatsapp"
    assert live.owner_channel("dashboard") == "webchat"
    assert live.is_owner("919999911111") and not live.is_owner("919999900001")


def test_audit_helpers_and_hashed_ids() -> None:
    entry = {"event": "decision", "payload": {"action": "accept"}}
    assert entry_event(entry) == "decision"
    assert entry_payload(entry) == {"action": "accept"}
    assert entry_payload({"event": "x"}) == {}
    assert hash_id("919999900001") == hash_id("919999900001")
    assert "9999" not in hash_id("919999900001")


def test_a_chit_header_with_the_shop_name_is_not_an_order_line() -> None:
    shop = Customer(
        customer_id="c1",
        shop_name="Jain Super Store",
        wa_id="919999900006",
        area="Lajpat Nagar",
        price_list_id="retail",
        credit_limit_paise=0,
        credit_days=0,
    )

    def line(text: str, qty: int | None = None) -> OrderLineDraft:
        quantity = None if qty is None else Decimal(qty)
        return OrderLineDraft(raw_text=text, product_text=text, quantity=quantity)

    assert is_own_letterhead(line("Jain Super Store"), shop)
    assert is_own_letterhead(line("JAIN SUPER STORE."), shop)
    assert not is_own_letterhead(line("Jain Super Store", 5), shop)  # a quantity: an order line
    assert not is_own_letterhead(line("Tata Salt 1kg"), shop)
