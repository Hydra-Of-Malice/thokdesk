"""Cue reading: cleaning, pack sizes, price points, names and sound keys."""

from __future__ import annotations

import pytest

from thokdesk.matching.cues import (
    clean,
    name_text,
    parse_pack_amount,
    parse_price_point,
    product_noun,
    read_cues,
    sound_key,
    word_key,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Parle-G 70 g.", "parle g 70 g"),
        ("Surf/Rin", "surf rin"),
        ("1.5kg atta", "1.5kg atta"),
        ("1/2 kg", "1/2 kg"),
        ("वो लाल वाला बिस्कुट!", "वो लाल वाला बिस्कुट"),
    ],
)
def test_clean_blanks_punctuation_but_keeps_numbers_and_vowel_signs(text: str, expected: str):
    assert clean(text) == expected


@pytest.mark.parametrize(
    ("text", "grams"),
    [
        ("surf 1kg", 1000.0),
        ("fortune 1L", 1000.0),
        ("clinic plus 5 ml", 5.0),
        ("parle g 70 g", 70.0),
        ("atta 1.5 kg", 1500.0),
        ("chini 1/2 kg", 500.0),
        ("aadha kilo chini", 500.0),
        ("paav kilo jeera", 250.0),
        ("5 किलो आटा", 5000.0),
        ("parle g", None),
        ("kurkure 5 lal", None),  # "5 l" followed by more letters is not a litre
    ],
)
def test_parse_pack_amount(text: str, grams: float | None):
    assert parse_pack_amount(clean(text)) == grams


@pytest.mark.parametrize(
    ("text", "paise"),
    [
        ("parle ji 5 wala", 500),
        ("₹5 wala", 500),
        ("Rs 10 wala", 1000),
        ("10 rupay wala", 1000),
        ("20 वाला", 2000),
        ("5 rupees", 500),
        ("surf 1kg", None),
    ],
)
def test_parse_price_point(text: str, paise: int | None):
    assert parse_price_point(clean(text)) == paise


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("bhaiya 2 peti parle ji 5 wala bhejo", "2 parle ji"),
        ("surf excel 1kg packet", "surf excel"),
        ("वो लाल वाला बिस्कुट", "लाल बिस्कुट"),
        ("kurkure masala ladi", "kurkure masala"),
    ],
)
def test_name_text_drops_cues_and_fillers(text: str, name: str):
    assert name_text(clean(text)) == name


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("kolget", "colgate"),
        ("sarf", "surf"),
        ("ji", "g"),
        ("बिस्कुट", "बिसकुट"),
        ("जि", "जी"),
        ("मक्खन", "मक्खन"),
    ],
)
def test_sound_key_collides_spelling_variants(a: str, b: str):
    assert sound_key(a) == sound_key(b)


def test_word_key_maps_colour_words_across_scripts():
    assert word_key("lal") == word_key("लाल") == word_key("red")
    assert word_key("neela") == word_key("blue")
    assert word_key("peela") != word_key("neela")


@pytest.mark.parametrize(
    ("words", "noun"),
    [
        (("namak", "नमक", "salt"), "salt"),
        (("cheeni", "chini", "चीनी", "sugar"), "sugar"),
        (("chai", "patti", "चाय", "tea"), "tea"),
        (("sabun", "साबुन", "soap"), "soap"),
        (("tel", "तेल", "oil"), "oil"),
        (("aata", "आटा", "atta"), "atta"),
        (("daal", "दाल", "dal"), "dal"),
        (("chawal", "चावल", "rice"), "rice"),
        (("मसाला", "masala"), "masala"),
        (("biskut", "बिस्कुट", "biscuits"), "biscuit"),
        (("sarson", "सरसों", "mustard"), "mustard"),
    ],
)
def test_product_nouns_map_hindi_and_devanagari_to_english(words: tuple[str, ...], noun: str):
    assert {product_noun(clean(word)) for word in words} == {noun}


def test_product_nouns_are_exact_words_only():
    assert product_noun("tata") is None
    assert product_noun("telly") is None  # not "tel"
    assert product_noun("namkeen") is None  # a snack, not salt


def test_word_key_maps_product_nouns_across_scripts():
    assert word_key("मसाला") == word_key("masala")
    assert word_key("नमक") == word_key("salt")


def test_read_cues_prefers_upstream_price_point():
    cues = read_cues("parle g 5 wala", price_point_paise=1000)
    assert cues.price_paise == 1000
    assert cues.name == "parle g"
    assert read_cues("parle g 5 wala").price_paise == 500


PRICES = frozenset({500, 1000, 2000, 10000})


@pytest.mark.parametrize(
    ("text", "price", "name"),
    [
        ("vim bar 10", 1000, "vim bar"),  # a small bare number the catalogue sells at: a price
        ("parle g 5", 500, "parle g"),
        ("lux 100", None, "lux 100"),  # above ₹50: usually grams, so it stays a name word
        ("parle 20-20", None, "parle 20 20"),  # two numbers: a product name
        ("maggi 12 pack", None, "maggi 12"),  # not the last word
        ("surf 1kg 20", None, "surf 20"),  # a written pack size rules it out
        ("kurkure 7", None, "kurkure 7"),  # nothing sells at ₹7
    ],
)
def test_bare_trailing_number_is_a_price_only_when_it_fits(
    text: str, price: int | None, name: str
) -> None:
    cues = read_cues(text, price_points=PRICES)
    assert (cues.price_paise, cues.name) == (price, name)
