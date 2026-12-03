"""``normalize``, ``detect_script``, ``phonetic_key`` and ``devanagari_key``."""

from __future__ import annotations

import pytest

from thokdesk.domain.enums import Script
from thokdesk.parsing import detect_script, devanagari_key, normalize, phonetic_key


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("116 rs", "₹116"),
        ("Rs 116", "₹116"),
        ("Rs. 116", "₹116"),
        ("INR 116", "₹116"),
        ("116/-", "₹116"),
        ("₹ 116", "₹116"),
        ("₹116/-", "₹116"),
        ("₹10 rs", "₹10"),
        ("10 rupay wala", "₹10 wala"),
        ("5rs wala", "₹5 wala"),
        ("116 रुपये", "₹116"),
        ("रु. 116", "₹116"),
        ("paanch rupaye wala", "paanch ₹ wala"),
        ("2 ₹116", "2 ₹116"),
    ],
)
def test_normalize_puts_rupee_before_the_number(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_normalize_digits_case_emoji_and_spaces() -> None:
    assert normalize("  PARLE-G   २ पेटी 🙏👍 ") == "parle-g 2 पेटी"


def test_normalize_keeps_words_that_contain_rs() -> None:
    assert normalize("Hershey's first") == "hershey's first"


@pytest.mark.parametrize(
    ("text", "script"),
    [
        ("parle g 2 peti", Script.LATIN),
        ("दो पेटी पारले", Script.DEVANAGARI),
        ("Parle जी दो पेटी", Script.MIXED),
        ("123 ₹", Script.UNKNOWN),
    ],
)
def test_detect_script(text: str, script: Script) -> None:
    assert detect_script(text) is script


class TestPhoneticKey:
    """The three fixes the matching module asked for."""

    def test_punctuation_separates_words(self) -> None:
        assert phonetic_key("Parle-G") == phonetic_key("parle ji") == phonetic_key("parle g")

    @pytest.mark.parametrize(("a", "b"), [("fortune", "forchun"), ("chota", "chhota")])
    def test_ch_is_its_own_sound(self, a: str, b: str) -> None:
        assert phonetic_key(a) == phonetic_key(b)

    def test_chai_and_kai_differ(self) -> None:
        assert phonetic_key("chai") != phonetic_key("kai")

    def test_kurkure_keys_on_k(self) -> None:
        assert phonetic_key("kurkure") == phonetic_key("kurkurey") == "krkr"

    def test_devanagari_is_ignored(self) -> None:
        assert phonetic_key("पारले") == ""
        assert phonetic_key("parle पारले") == phonetic_key("parle")

    @pytest.mark.parametrize(
        ("a", "b"),
        [
            ("colgate", "kolget"),
            ("toor dal", "tur daal"),
            ("Surf Excel", "surf exel"),
            ("Haldiram", "haldiraam"),
            ("phenyl", "fenyl"),
        ],
    )
    def test_common_spelling_variants(self, a: str, b: str) -> None:
        assert phonetic_key(a) == phonetic_key(b)

    def test_word_order_is_kept(self) -> None:
        assert phonetic_key("parle g") != phonetic_key("g parle")


class TestDevanagariKey:
    @pytest.mark.parametrize(
        ("a", "b"),
        [("बिस्कुट", "बिसकुट"), ("पारले", "पार्ले"), ("जी", "जि"), ("शैम्पू", "सैम्पू")],
    )
    def test_spelling_variants_match(self, a: str, b: str) -> None:
        assert devanagari_key(a) == devanagari_key(b)

    def test_different_words_differ(self) -> None:
        assert devanagari_key("पारले") != devanagari_key("मैगी")

    def test_roman_is_ignored(self) -> None:
        assert devanagari_key("parle पारले") == devanagari_key("पारले")
        assert devanagari_key("parle") == ""
