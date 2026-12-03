"""Formatting helpers, figure extraction and template completeness."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from thokdesk.domain import Language, ReasonCode, UnitKind
from thokdesk.replies.figures import AMOUNT, NUMBER, PERCENT, canonical, extract_figures
from thokdesk.replies.formatting import clock_numbers, format_qty
from thokdesk.replies.templates import clock, en, hi, hi_latn, unit_word


@pytest.mark.parametrize(
    ("value", "expected"),
    [(Decimal("2.50"), "2.5"), (Decimal("2.0"), "2"), (1440, "1,440"), (12000, "12,000"), (0, "0")],
)
def test_format_qty(value: Decimal | int, expected: str) -> None:
    assert format_qty(value) == expected


def test_clock_is_ist_in_every_language() -> None:
    moment = datetime(2026, 12, 4, 12, 30, tzinfo=UTC)  # 18:00 IST
    assert clock(Language.HINGLISH, moment) == "4 Dec, shaam 6:00 baje"
    assert clock(Language.HINDI, moment) == "4 दिसंबर, शाम 6:00 बजे"
    assert clock(Language.ENGLISH, moment) == "4 Dec, 6:00 PM"
    assert clock(Language.ENGLISH, datetime(2026, 12, 4, 0, 15)) == "4 Dec, 12:15 AM"
    assert clock_numbers(moment) >= {Decimal(4), Decimal(6), Decimal(18), Decimal(0)}


@pytest.mark.parametrize(
    ("text", "kind", "value"),
    [
        ("₹1,26,500", AMOUNT, Decimal("126500")),
        ("Rs. 126.50", AMOUNT, Decimal("126.50")),
        ("INR 126,500", AMOUNT, Decimal("126500")),
        ("126 rupaye", AMOUNT, Decimal("126")),
        ("126 रुपये", AMOUNT, Decimal("126")),
        ("रु. १२६", AMOUNT, Decimal("126")),
        ("126/-", AMOUNT, Decimal("126")),
        ("5%", PERCENT, Decimal("5")),
        ("288 pcs", NUMBER, Decimal("288")),
    ],
)
def test_extract_figures(text: str, kind: str, value: Decimal) -> None:
    [figure] = extract_figures(canonical(text))
    assert (figure.kind, figure.value) == (kind, value)


def test_quantity_before_a_price_is_not_an_amount() -> None:
    figures = extract_figures(canonical("2 ₹600"))
    assert [(f.kind, f.value) for f in figures] == [(NUMBER, 2), (AMOUNT, 600)]


def test_every_language_has_the_same_template_keys() -> None:
    assert set(hi.TEMPLATES) == set(hi_latn.TEMPLATES) == set(en.TEMPLATES)


@pytest.mark.parametrize("language", list(Language))
def test_every_unit_has_a_word(language: Language) -> None:
    for unit in UnitKind:
        assert unit_word(language, unit)


def test_every_reason_code_has_owner_wording() -> None:
    assert set(en.REASONS) == set(ReasonCode)


def test_every_button_title_fits_whatsapp() -> None:
    for templates in (hi.TEMPLATES, hi_latn.TEMPLATES, en.TEMPLATES):
        for key, text in templates.items():
            if key.startswith("button."):
                assert len(text) <= 20, text
