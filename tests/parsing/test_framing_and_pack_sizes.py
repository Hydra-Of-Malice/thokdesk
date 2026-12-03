"""Regressions from the orders eval: framing lines and pack sizes read as quantities."""

from __future__ import annotations

from decimal import Decimal

import pytest

from thokdesk.domain.enums import UnitKind
from thokdesk.parsing import normalize, rule_extract, split_order_lines


def _lines(text: str) -> list[tuple[str, Decimal | None, UnitKind | None]]:
    return [(line.product_text, line.quantity, line.unit) for line in rule_extract(text).lines]


class TestFramingLines:
    """Headers, greetings, thanks and sign-offs are not order lines."""

    @pytest.mark.parametrize(
        "text",
        [
            "Bhaiya order likh lo:\n- 2 dabba perk\n- 3 peti maggi",
            "Sharma ji ka order -\n- 2 dabba perk\n- 3 peti maggi",
            "Namaste ji, ye maal bhej dena:\n1. 2 dabba perk\n2. 3 peti maggi",
            "Hi, please send the following:\n2 dabba perk\n3 peti maggi",
            "नमस्ते जी, ऑर्डर लिखिए:\n2 dabba perk\n3 peti maggi",
            "Order for tomorrow:\n2 dabba perk\n3 peti maggi",
            "2 dabba perk\n3 peti maggi\nDhanyavaad",
            "2 dabba perk\n3 peti maggi\nधन्यवाद",
            "2 dabba perk\n3 peti maggi\nPlease send the bill too.",
            "2 dabba perk\n3 peti maggi\nBill bhi bhej dena",
            "2 dabba perk\n3 peti maggi\nPlease deliver by Thursday.",
        ],
    )
    def test_only_the_items_remain(self, text: str) -> None:
        assert _lines(text) == [
            ("perk", Decimal(2), UnitKind.INNER),
            ("maggi", Decimal(3), UnitKind.CASE),
        ]

    def test_polite_words_in_a_product_line_are_kept(self) -> None:
        assert _lines("bhaiya 2 peti maggi") == [("maggi", Decimal(2), UnitKind.CASE)]
        assert _lines("Namaste ji, 2 peti maggi bhej dena") == [
            ("maggi", Decimal(2), UnitKind.CASE)
        ]

    def test_a_product_without_quantity_at_the_end_is_kept(self) -> None:
        lines = _lines("2 peti parle\n3 peti surf\nmaggi bhi bhejna")
        assert lines[-1] == ("maggi", None, None)

    def test_a_first_line_without_a_framing_word_is_kept(self) -> None:
        lines = _lines("Maggi masala\n2 peti parle\n3 peti surf")
        assert lines[0] == ("maggi masala", None, None)

    def test_purchase_order_title_and_address_are_skipped(self) -> None:
        text = (
            "PURCHASE ORDER SM/PO/2026/0042\n"
            "Sunrise Mart, Lajpat Nagar\n"
            "Item Code | Description | Qty | UOM\n"
            "SM-2001 | PARLE-G 65G | 2 | CS\n"
            "SM-2002 | MAGGI 70G | 3 | CS\n"
            "Please deliver by Monday."
        )
        lines = rule_extract(text).lines
        assert [(line.buyer_item_code, line.quantity) for line in lines] == [
            ("SM-2001", Decimal(2)),
            ("SM-2002", Decimal(3)),
        ]

    def test_repeat_order_words_are_not_items(self) -> None:
        assert rule_extract("Same as last time").lines == []
        assert _lines("Same as last time, aur 2 peti maggi") == [
            ("maggi", Decimal(2), UnitKind.CASE)
        ]
        assert _lines("nice time 2 peti") == [("nice time", Decimal(2), UnitKind.CASE)]


class TestPackSizes:
    """A number after a product name is a pack size when the line already has a count."""

    @pytest.mark.parametrize(
        ("text", "product", "quantity", "unit"),
        [
            ("4 peti tata tea premium 250", "tata tea premium 250", "4", UnitKind.CASE),
            ("15 peti lays green 10", "lays green 10", "15", UnitKind.CASE),
            ("dhai darjan closeup 80", "closeup 80", "2.5", UnitKind.DOZEN),
            ("ek ctn godrej no 1", "godrej no 1", "1", UnitKind.CASE),
            ("surf excel 1kg 2 peti", "surf excel 1kg", "2", UnitKind.CASE),
            ("maggi 70 2 dabba", "maggi 70", "2", UnitKind.INNER),
            ("colgate 100 gm ke 3 dozen", "colgate 100 gm", "3", UnitKind.DOZEN),
            ("agarbatti 20 sticks 2 cases", "agarbatti 20 sticks", "2", UnitKind.CASE),
            ("Cadbury 5 Star x 3 inners", "cadbury 5 star", "3", UnitKind.INNER),
            ("maggi 12 pack - 1 peti", "maggi 12 pack", "1", UnitKind.CASE),
            ("मैगी 4 पैक - ५ पेटी", "मैगी 4 पैक", "5", UnitKind.CASE),
            ("2 peti parle 20-20", "parle 20-20", "2", UnitKind.CASE),
            ("do peti 50-50 biscuit", "50-50 biscuit", "2", UnitKind.CASE),
            ("1 case Maggi 2-Minute Noodles", "maggi 2 noodles", "1", UnitKind.CASE),
        ],
    )
    def test_pack_size_stays_in_the_name(
        self, text: str, product: str, quantity: str, unit: UnitKind
    ) -> None:
        assert _lines(text) == [(product, Decimal(quantity), unit)]

    def test_a_number_ending_a_second_product_is_still_its_quantity(self) -> None:
        assert _lines("parle 2 peti maggi 3") == [
            ("parle", Decimal(2), UnitKind.CASE),
            ("maggi", Decimal(3), None),
        ]

    def test_without_a_count_the_bare_number_is_the_quantity(self) -> None:
        assert _lines("Hardiram bhujia 1 kg 10") == [("hardiram bhujia 1 kg", Decimal(10), None)]

    def test_range_is_still_a_range(self) -> None:
        assert _lines("2-3 peti parle") == [("parle", None, UnitKind.CASE)]


class TestPricePointBeforeCount:
    def test_currency_word_belongs_to_the_number_before_it(self) -> None:
        assert normalize("parleg 5 rupay 2 carton") == "parleg ₹5 2 carton"
        assert normalize("parle 10 rs 3 peti") == "parle ₹10 3 peti"

    @pytest.mark.parametrize(
        ("text", "paise"), [("parleg 5 rupay 2 carton", 500), ("Parle G ₹10 3 peti", 1000)]
    )
    def test_amount_between_name_and_count_is_the_pack(self, text: str, paise: int) -> None:
        (line,) = rule_extract(text).lines
        assert line.price_point_paise == paise
        assert line.quantity is not None

    def test_amount_after_the_count_is_not_a_price_point(self) -> None:
        (line,) = rule_extract("Parle 2 peti ₹116").lines
        assert line.price_point_paise is None


class TestAndInNames:
    @pytest.mark.parametrize(
        ("text", "segments"),
        [
            ("head and shoulders 1 case", ["head and shoulders 1 case"]),
            ("2 cases head and shoulders", ["2 cases head and shoulders"]),
            ("parle 2 peti and maggi 3 peti", ["parle 2 peti", "maggi 3 peti"]),
            ("parle 2 peti aur maggi", ["parle 2 peti", "maggi"]),
        ],
    )
    def test_single_word_and_is_part_of_a_name(self, text: str, segments: list[str]) -> None:
        assert split_order_lines(text) == segments
