"""``parse_number_word``: Hindi, Hinglish and English number words, fractions and scales."""

from __future__ import annotations

from decimal import Decimal

import pytest

from thokdesk.parsing import parse_number_word


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("ek", "1"),
        ("do", "2"),
        ("teen", "3"),
        ("chaar", "4"),
        ("paanch", "5"),
        ("chhe", "6"),
        ("das", "10"),
        ("gyarah", "11"),
        ("barah", "12"),
        ("pandrah", "15"),
        ("unnees", "19"),
        ("pachees", "25"),
        ("pachchees", "25"),
        ("pachaas", "50"),
        ("pachpan", "55"),
        ("sattar", "70"),
        ("assi", "80"),
        ("nabbe", "90"),
        ("ninyanave", "99"),
        ("sau", "100"),
        ("Twelve", "12"),
        ("24", "24"),
    ],
)
def test_roman_cardinals(word: str, expected: str) -> None:
    assert parse_number_word(word) == Decimal(expected)


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("दो", "2"),
        ("तीन", "3"),
        ("पांच", "5"),
        ("पाँच", "5"),
        ("बारह", "12"),
        ("पच्चीस", "25"),
        ("पचास", "50"),
        ("साठ", "60"),
        ("अस्सी", "80"),
        ("सौ", "100"),
        ("२४", "24"),
    ],
)
def test_devanagari_cardinals(word: str, expected: str) -> None:
    assert parse_number_word(word) == Decimal(expected)


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("dedh", "1.5"),
        ("derh", "1.5"),
        ("dhai", "2.5"),
        ("dhaai", "2.5"),
        ("adhai", "2.5"),
        ("aadha", "0.5"),
        ("paav", "0.25"),
        ("डेढ़", "1.5"),
        ("ढाई", "2.5"),
        ("आधा", "0.5"),
        ("1/2", "0.5"),
        ("½", "0.5"),
        ("2½", "2.5"),
    ],
)
def test_fractions(word: str, expected: str) -> None:
    assert parse_number_word(word) == Decimal(expected)


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("sawa do", "2.25"),
        ("saade teen", "3.5"),
        ("paune do", "1.75"),
        ("साढ़े तीन", "3.5"),
        ("सवा पांच", "5.25"),
        ("पौने चार", "3.75"),
        ("sawa", "1.25"),
        ("paune", "0.75"),
        ("sawa sau", "125"),
        ("paune do sau", "175"),
        ("dedh sau", "150"),
        ("ek sau bees", "120"),
        ("do hazaar paanch sau", "2500"),
        ("dhai hazaar", "2500"),
        ("ek lakh", "100000"),
        ("दो हज़ार", "2000"),
    ],
)
def test_prefixes_and_scales(phrase: str, expected: str) -> None:
    assert parse_number_word(phrase) == Decimal(expected)


@pytest.mark.parametrize("text", ["saade", "peti", "do peti", "parle", "", "₹"])
def test_not_a_single_number(text: str) -> None:
    assert parse_number_word(text) is None


def test_saath_is_sixty_without_context() -> None:
    # Out of context the word is the number; ``parse_quantities`` applies the "with" rules.
    assert parse_number_word("saath") == Decimal(60)
