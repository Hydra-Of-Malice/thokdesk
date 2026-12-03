"""``rule_extract`` on the messy-order edge cases (research notes, section 10) and PO lines."""

from __future__ import annotations

from decimal import Decimal

import pytest

from thokdesk.domain.enums import Intent, Language, UnitKind
from thokdesk.domain.orders import OrderLineDraft
from thokdesk.parsing import rule_extract


def _line(text: str) -> OrderLineDraft:
    result = rule_extract(text)
    assert len(result.lines) == 1, result.lines
    return result.lines[0]


def _summary(line: OrderLineDraft) -> tuple[str, Decimal | None, UnitKind | None]:
    return line.product_text, line.quantity, line.unit


@pytest.mark.parametrize(
    ("text", "product", "quantity", "unit"),
    [
        ("Surf excel dedh darjan, 1 kg wala", "surf excel 1 kg wala", "1.5", UnitKind.DOZEN),
        ("Saade teen kilo jeera khula", "jeera khula", "3.5", UnitKind.KG),
        ("Chini ek katta", "chini", "1", UnitKind.BAG),
        ("Ek gross maachis", "maachis", "1", UnitKind.GROSS),
        ("Aadha carton Colgate 100 gram", "colgate 100 gram", "0.5", UnitKind.CASE),
        ("Fortune das peti", "fortune", "10", UnitKind.CASE),
        ("Vim bar paune do sau", "vim bar", "175", None),
        ("Pila Maggi 1 peti", "pila maggi", "1", UnitKind.CASE),
        ("Hardiram bhujia 1 kg 10", "hardiram bhujia 1 kg", "10", None),
        ("Santoor safed 4 inner", "santoor safed", "4", UnitKind.INNER),
        ("Toor dal do kilo", "toor dal", "2", UnitKind.KG),
        ("Sirf 1 dabba Eno bhej do", "eno", "1", UnitKind.INNER),
        ("2peti parle", "parle", "2", UnitKind.CASE),
    ],
)
def test_single_line_orders(text: str, product: str, quantity: str, unit: UnitKind | None) -> None:
    result = rule_extract(text)
    assert result.intent is Intent.ORDER
    assert [_summary(line) for line in result.lines] == [(product, Decimal(quantity), unit)]
    assert result.lines[0].source == "rules"


def test_price_point_after_the_order() -> None:
    line = _line("Bhaiya 2 peti Parle-G bhej do, 5 wala")
    assert _summary(line) == ("parle-g 5 wala", Decimal(2), UnitKind.CASE)
    assert line.price_point_paise == 500
    assert line.quantity_text == "2 peti"


def test_twelve_wala_box_keeps_the_ambiguity_in_the_name() -> None:
    line = _line("Maggi 12 wala box 3")
    assert _summary(line) == ("maggi 12 wala", Decimal(3), UnitKind.INNER)
    assert line.price_point_paise is None


def test_rupay_wala_price_point() -> None:
    line = _line("Clinic Plus 1 rupay wala 5 ladi")
    assert _summary(line) == ("clinic plus ₹1 wala", Decimal(5), UnitKind.STRIP)
    assert line.price_point_paise == 100


def test_colour_name_with_ka_price_point() -> None:
    line = _line("Laal wala biscuit 5 ka 2 peti")
    assert _summary(line) == ("laal wala biscuit 5 ka", Decimal(2), UnitKind.CASE)
    assert line.price_point_paise == 500


def test_range_is_not_guessed() -> None:
    result = rule_extract("Do-teen peti Thums Up rakh dena")
    (line,) = result.lines
    assert _summary(line) == ("thums up", None, UnitKind.CASE)
    assert "line 1: quantity unclear: 2 or 3" in result.notes


def test_self_correction_keeps_the_last_count() -> None:
    result = rule_extract("Kurkure 5 wala do (2) peti… nahi teen kar do")
    (line,) = result.lines
    assert _summary(line) == ("kurkure 5 wala", Decimal(3), UnitKind.CASE)
    assert line.quantity_text == "teen peti"
    assert line.price_point_paise == 500
    assert any("self-correction" in note for note in result.notes)


def test_shared_quantity_is_not_copied_to_the_first_line() -> None:
    first, second = rule_extract("Lux 10 wala, aur 20 wala bhi 2 darjan").lines
    assert (first.quantity, first.price_point_paise) == (None, 1000)
    assert (second.quantity, second.unit, second.price_point_paise) == (
        Decimal(2),
        UnitKind.DOZEN,
        2000,
    )


def test_spend_amount_is_not_a_price_point() -> None:
    result = rule_extract("500 rupay ka kaju")
    assert result.intent is Intent.ORDER
    line = _line("500 rupay ka kaju")
    assert _summary(line) == ("kaju", None, None)
    assert line.price_point_paise is None
    assert any("spend amount" in note for note in result.notes)


class TestSaathInOrders:
    def test_voice_note_saath_packet_and_saat(self) -> None:
        lux, dettol = rule_extract("Lux saath packet aur Dettol saat").lines
        assert _summary(lux) == ("lux", Decimal(60), UnitKind.PIECE)
        assert _summary(dettol) == ("dettol", Decimal(7), None)

    def test_ke_saath_joins_products(self) -> None:
        line = _line("Parle ke saath Maggi bhi bhejna 2 peti")
        assert _summary(line) == ("parle maggi", Decimal(2), UnitKind.CASE)


def test_devanagari_lines() -> None:
    result = rule_extract("२ पेटी पारले जी, 3 डिब्बे बॉर्नविटा")
    assert result.language is Language.HINDI
    assert [_summary(line) for line in result.lines] == [
        ("पारले जी", Decimal(2), UnitKind.CASE),
        ("बॉर्नविटा", Decimal(3), UnitKind.INNER),
    ]


def test_abbreviated_chit_with_slashes() -> None:
    lines = rule_extract("Sf Exl 1kg - 6 / Clg 200 x 12 / Tata nmk 1/2 pt").lines
    assert [_summary(line) for line in lines] == [
        ("sf exl 1kg", Decimal(6), None),
        ("clg 200", Decimal(12), None),
        ("tata nmk", Decimal("0.5"), UnitKind.CASE),
    ]


def test_numbered_multi_line_chit() -> None:
    text = (
        "1. Parle G 5 wala - 2 peti\n2. Maggi masala 12 wala - 3 dabba\n3. Surf excel 1kg - 6 pcs"
    )
    lines = rule_extract(text).lines
    assert [_summary(line) for line in lines] == [
        ("parle g 5 wala", Decimal(2), UnitKind.CASE),
        ("maggi masala 12 wala", Decimal(3), UnitKind.INNER),
        ("surf excel 1kg", Decimal(6), UnitKind.PIECE),
    ]
    assert [line.price_point_paise for line in lines] == [500, None, None]


def test_two_items_in_one_segment() -> None:
    lines = rule_extract("parle 2 peti maggi 3 dabba").lines
    assert [_summary(line) for line in lines] == [
        ("parle", Decimal(2), UnitKind.CASE),
        ("maggi", Decimal(3), UnitKind.INNER),
    ]


def test_quantity_in_its_own_segment_completes_the_line() -> None:
    line = _line("Woh naya shampoo jo TV pe aa raha hai, 1 darjan")
    assert (line.quantity, line.unit) == (Decimal(1), UnitKind.DOZEN)
    assert "shampoo" in line.product_text


def test_exclusion_is_kept_as_a_note() -> None:
    result = rule_extract("Hardiram bhujia 1 kg 10, Bikaner wala nahi")
    assert "Bikaner wala nahi" in result.lines[0].raw_text
    assert "line 1: qualifier: 'Bikaner wala nahi'" in result.notes


class TestPurchaseOrders:
    def test_english_po_line_with_item_code(self) -> None:
        line = _line("MS-0457 Detergent pwdr 1kg x 24")
        assert _summary(line) == ("detergent pwdr 1kg", Decimal(24), None)
        assert line.buyer_item_code == "MS-0457"
        assert line.quantity_text == "x 24"

    def test_po_document_skips_headers_and_totals(self) -> None:
        text = (
            "PURCHASE ORDER\n"
            "PO No: 4471\n"
            "Item Code | Description | Qty | Unit\n"
            "MS-0457 | Detergent pwdr 1kg | 24 | CS\n"
            "MS-0912 | Tea premium 250g | 12 | EA\n"
            "Total | 36\n"
        )
        lines = rule_extract(text).lines
        assert [line.buyer_item_code for line in lines] == ["MS-0457", "MS-0912"]
        assert [(line.quantity, line.unit) for line in lines] == [
            (Decimal(24), UnitKind.CASE),
            (Decimal(12), UnitKind.PIECE),
        ]


class TestAskedPrices:
    def test_counter_price_on_the_line(self) -> None:
        result = rule_extract("100 carton Parle-G 116 lagao")
        assert result.intent is Intent.PRICE_ASK
        line = result.lines[0]
        assert _summary(line) == ("parle-g", Decimal(100), UnitKind.CASE)
        assert line.asked_unit_price_paise == 11600

    def test_conditional_order_price(self) -> None:
        result = rule_extract("Agar 1460 mein do to 10 peti Fortune lunga")
        assert result.intent is Intent.PRICE_ASK
        line = result.lines[0]
        assert (line.quantity, line.asked_unit_price_paise) == (Decimal(10), 146000)

    def test_ask_in_its_own_segment_attaches_to_the_previous_line(self) -> None:
        lines = rule_extract("Parle G 5 wala 100 peti, ₹116 karo").lines
        assert len(lines) == 1
        assert lines[0].asked_unit_price_paise == 11600

    def test_price_point_is_not_an_asked_price(self) -> None:
        line = _line("Parle G 5 wala 2 peti")
        assert (line.price_point_paise, line.asked_unit_price_paise) == (500, None)


class TestNotOrders:
    @pytest.mark.parametrize(
        ("text", "intent"),
        [
            ("Namaste bhaiya", Intent.GREETING),
            ("Hi", Intent.GREETING),
            ("haan theek hai", Intent.CONFIRM),
            ("Payment kar diya UPI se", Intent.PAYMENT_CLAIM),
            ("Cheque salesman ko de diya tha, 15 tareekh ka", Intent.PAYMENT_CLAIM),
        ],
    )
    def test_no_lines(self, text: str, intent: Intent) -> None:
        result = rule_extract(text)
        assert result.intent is intent
        assert result.lines == []

    def test_enquiry_keeps_the_product(self) -> None:
        result = rule_extract("Fortune ka aaj rate kya hai? 5 peti ka?")
        assert result.intent is Intent.ENQUIRY
        assert _summary(result.lines[0]) == ("fortune", Decimal(5), UnitKind.CASE)


class TestRepeatOrders:
    @pytest.mark.parametrize(
        "text", ["Wahi pichhli baar wala bhej do", "Same as last time", "पिछली बार वाला भेज दो"]
    )
    def test_repeat_without_lines(self, text: str) -> None:
        result = rule_extract(text)
        assert result.intent is Intent.ORDER
        assert result.lines == []
        assert "repeat_last_order" in result.notes

    def test_repeat_plus_an_extra_line(self) -> None:
        result = rule_extract("Pichhli baar wala, aur 2 peti Maggi")
        assert "repeat_last_order" in result.notes
        assert [_summary(line) for line in result.lines] == [("maggi", Decimal(2), UnitKind.CASE)]


def test_change_adds_a_line() -> None:
    result = rule_extract("Aur 2 dabba Vim bar bhi daal dena")
    assert result.intent is Intent.CHANGE
    assert [_summary(line) for line in result.lines] == [("vim bar", Decimal(2), UnitKind.INNER)]


def test_raw_text_keeps_the_original_spelling() -> None:
    line = _line("Bhaiya 2 PETI Parle-G")
    assert line.raw_text == "Bhaiya 2 PETI Parle-G"
    assert line.quantity_text == "2 peti"
