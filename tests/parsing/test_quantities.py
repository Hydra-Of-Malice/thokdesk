"""``parse_quantities``, ``resolve_quantity``, ``parse_price_paise`` and ``normalize_unit``."""

from __future__ import annotations

from decimal import Decimal

import pytest

from thokdesk.domain.enums import UnitKind
from thokdesk.parsing import (
    normalize,
    normalize_unit,
    parse_price_paise,
    parse_quantities,
    resolve_quantity,
)


def _values(text: str) -> list[tuple[Decimal, UnitKind | None]]:
    return [(q.value, q.unit) for q in parse_quantities(text)]


@pytest.mark.parametrize(
    ("word", "unit"),
    [
        ("peti", UnitKind.CASE),
        ("पेटी", UnitKind.CASE),
        ("carton", UnitKind.CASE),
        ("Ctn.", UnitKind.CASE),
        ("CS", UnitKind.CASE),
        ("dabba", UnitKind.INNER),
        ("डिब्बे", UnitKind.INNER),
        ("box", UnitKind.INNER),
        ("ladi", UnitKind.STRIP),
        ("लड़ी", UnitKind.STRIP),
        ("darjan", UnitKind.DOZEN),
        ("दर्जन", UnitKind.DOZEN),
        ("gross", UnitKind.GROSS),
        ("katta", UnitKind.BAG),
        ("bori", UnitKind.BAG),
        ("kilo", UnitKind.KG),
        ("kg", UnitKind.KG),
        ("किलो", UnitKind.KG),
        ("gram", UnitKind.GRAM),
        ("litre", UnitKind.LITRE),
        ("ml", UnitKind.ML),
        ("packet", UnitKind.PIECE),
        ("pkt", UnitKind.PIECE),
        ("pcs", UnitKind.PIECE),
        ("nag", UnitKind.PIECE),
        ("EA", UnitKind.PIECE),
    ],
)
def test_normalize_unit(word: str, unit: UnitKind) -> None:
    assert normalize_unit(word) is unit


@pytest.mark.parametrize("word", ["parle", "wala", "2 peti", ""])
def test_normalize_unit_rejects_non_units(word: str) -> None:
    assert normalize_unit(word) is None


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("2 peti", "2", UnitKind.CASE),
        ("2peti", "2", UnitKind.CASE),
        ("5kg", "5", UnitKind.KG),
        ("dhai peti", "2.5", UnitKind.CASE),
        ("dedh darjan", "1.5", UnitKind.DOZEN),
        ("saade teen kilo", "3.5", UnitKind.KG),
        ("paune do sau packet", "175", UnitKind.PIECE),
        ("ek katta", "1", UnitKind.BAG),
        ("२ पेटी", "2", UnitKind.CASE),
        ("तीन डिब्बे", "3", UnitKind.INNER),
        ("पाँच लड़ी", "5", UnitKind.STRIP),
        ("box 3", "3", UnitKind.INNER),
        ("x 24", "24", None),
        ("qty: 24", "24", None),
        ("aadha carton", "0.5", UnitKind.CASE),
        ("paav kilo", "0.25", UnitKind.KG),
    ],
)
def test_resolve_quantity(text: str, value: str, unit: UnitKind | None) -> None:
    quantity = resolve_quantity(text)
    assert quantity is not None
    assert (quantity.value, quantity.unit) == (Decimal(value), unit)


def test_offsets_index_the_normalized_text() -> None:
    text = "Bhaiya  2 PETI parle"
    (mention,) = parse_quantities(text)
    assert normalize(text)[mention.start : mention.end] == mention.text == "2 peti"
    assert mention.unit_text == "peti"


class TestPricePoints:
    def test_rupee_wala_is_a_price_point(self) -> None:
        (mention,) = parse_quantities("parle ₹5 wala")
        assert mention.price_point_paise == 500
        assert mention.unit is None

    def test_rupay_word_wala_is_a_price_point(self) -> None:
        (mention,) = parse_quantities("10 rupay wala")
        assert mention.price_point_paise == 1000

    def test_bare_standard_wala_is_a_price_point(self) -> None:
        (mention,) = parse_quantities("parle g 5 wala")
        assert mention.price_point_paise == 500

    def test_twelve_wala_box_stays_ambiguous(self) -> None:
        mentions = parse_quantities("Maggi 12 wala box 3")
        wala = mentions[0]
        assert wala.value == 12 and wala.price_point_paise is None and wala.unit is None
        assert (mentions[1].value, mentions[1].unit) == (3, UnitKind.INNER)

    def test_five_wala_before_a_unit_is_not_a_price_point(self) -> None:
        # "5 wala dabba" may be a box of 5: keep it ambiguous.
        (mention,) = parse_quantities("5 wala dabba")
        assert mention.price_point_paise is None

    def test_price_point_is_never_the_ordered_quantity(self) -> None:
        assert resolve_quantity("₹5 wala") is None
        assert resolve_quantity("12 wala") is None

    def test_measure_wala_is_a_pack_size(self) -> None:
        quantity = resolve_quantity("1 kg wala 6 pcs")
        assert quantity is not None
        assert (quantity.value, quantity.unit) == (6, UnitKind.PIECE)


class TestSaath:
    """ "saath" means "with" far more often than 60; never turn the conjunction into a number."""

    @pytest.mark.parametrize(
        "text",
        [
            "Parle ke saath Maggi",
            "iske saath 2 peti maggi",
            "parle saath maggi",
            "Maggi bhi saath me bhej dena",
            "मैगी के साथ पारले",
        ],
    )
    def test_saath_as_with_is_not_sixty(self, text: str) -> None:
        assert Decimal(60) not in [q.value for q in parse_quantities(text)]

    def test_saath_before_a_unit_is_sixty(self) -> None:
        assert _values("Lux saath packet") == [(Decimal(60), UnitKind.PIECE)]

    def test_saath_with_a_possessive_is_never_sixty(self) -> None:
        assert _values("uske saath packet") == []


class TestDoAsVerb:
    @pytest.mark.parametrize(
        "text",
        ["parle bhej do", "kar do", "mujhe maggi do", "do na bhaiya", "rakh do"],
    )
    def test_do_as_give_is_not_two(self, text: str) -> None:
        assert parse_quantities(text) == []

    @pytest.mark.parametrize(
        "text", ["do peti parle", "Lux do", "toor dal do kilo", "bhej do peti"]
    )
    def test_do_as_number(self, text: str) -> None:
        assert [q.value for q in parse_quantities(text)] == [Decimal(2)]


class TestRangesAndConflicts:
    @pytest.mark.parametrize(
        ("text", "values"),
        [
            ("do-teen peti", ["2", "3"]),
            ("2-3 peti", ["2", "3"]),
            ("do ya teen peti", ["2", "3"]),
            ("2 se 3 peti", ["2", "3"]),
            ("do teen peti", ["2", "3"]),
            ("do (3) peti", ["2", "3"]),
        ],
    )
    def test_range_lists_every_value(self, text: str, values: list[str]) -> None:
        mentions = parse_quantities(text)
        assert [m.value for m in mentions] == [Decimal(v) for v in values]
        assert {m.unit for m in mentions} == {UnitKind.CASE}
        assert resolve_quantity(text) is None

    def test_matching_echo_is_one_number(self) -> None:
        assert _values("do (2) peti") == [(Decimal(2), UnitKind.CASE)]


class TestNotQuantities:
    @pytest.mark.parametrize(
        "text",
        [
            "116 lagao",
            "₹116 me do",
            "rate 130 karo",
            "2% extra",
            "15 tareekh",
            "12+2 free",
            "₹12,450 paid",
            "MS-0457",
        ],
    )
    def test_prices_dates_schemes_and_codes(self, text: str) -> None:
        assert parse_quantities(text) == []

    def test_code_digits_are_skipped_but_multiplier_is_read(self) -> None:
        assert _values("MS-0457 Detergent pwdr 1kg x 24") == [
            (Decimal(1), UnitKind.KG),
            (Decimal(24), None),
        ]


class TestPrices:
    @pytest.mark.parametrize(
        ("text", "paise"),
        [
            ("₹116", 11600),
            ("Rs. 116", 11600),
            ("116 rs", 11600),
            ("116/-", 11600),
            ("116.50", 11650),
            ("ek sau solah", 11600),
            ("116 rupay", 11600),
            ("₹1,460", 146000),
            ("116 lagao", 11600),
        ],
    )
    def test_parse_price_paise(self, text: str, paise: int) -> None:
        assert parse_price_paise(text) == paise

    @pytest.mark.parametrize("text", ["", "parle", "116 or 120", "2 peti"])
    def test_no_single_price(self, text: str) -> None:
        assert parse_price_paise(text) is None
