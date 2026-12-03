"""Generic product nouns and the ``unsaid`` feature, on a small catalogue built for these cases.

The catalogue mirrors two patterns that cost accepts on the eval: a line extension that shares
the plain product's words and price ("Parle-G" vs "Parle-G Gold", both Rs 10; "Tata Salt" vs
"Tata Salt Lite"), and pack sizes of one product where a bare alias was filed under one pack only
("maaza"). It also has brands whose only Hindi noun sits in one SKU's alias ("surajmukhi tel
fortune", "lux bada sabun"). All SKUs, prices and aliases are invented for tests.
"""

from __future__ import annotations

import pytest

from tests.matching.support import (
    NO_HISTORY,
    SHOP,
    HashingEmbedder,
    OverlapReranker,
    _sku,
    draft,
    history_of,
)
from thokdesk.domain import Catalogue, MatchResult, MatchStatus
from thokdesk.matching import CatalogueIndex, Matcher
from thokdesk.matching.features import SAID_IN_FULL

CATALOGUE = Catalogue(
    skus=[
        _sku(
            "PG-5",
            "Parle-G Glucose Biscuits 65 g (₹5 pack)",
            "Parle",
            "65 g",
            500,
            price_point_paise=500,
            aliases=("parle g 5 wala", "पारले जी 5 वाला"),
        ),
        _sku(
            "PG-10",
            "Parle-G Glucose Biscuits 130 g (₹10 pack)",
            "Parle",
            "130 g",
            1000,
            price_point_paise=1000,
            aliases=("parle g 10 wala", "पारले जी 10 वाला"),
        ),
        _sku(
            "PG-20",
            "Parle-G Glucose Biscuits 250 g (₹20 pack)",
            "Parle",
            "250 g",
            2000,
            price_point_paise=2000,
            aliases=("parle g 20 wala", "पारले जी 20 वाला"),
        ),
        _sku(
            "PG-GOLD-10",
            "Parle-G Gold Biscuits 100 g (₹10 pack)",
            "Parle",
            "100 g",
            1000,
            price_point_paise=1000,
            aliases=("parle g gold", "parle gold 10 wala", "पारले जी गोल्ड"),
        ),
        _sku(
            "SALT-1KG",
            "Tata Salt Iodised 1 kg",
            "Tata",
            "1 kg",
            2800,
            aliases=("tata namak", "tata salt", "टाटा नमक"),
        ),
        _sku(
            "SALT-LITE-1KG",
            "Tata Salt Lite Low Sodium 1 kg",
            "Tata",
            "1 kg",
            4800,
            aliases=("tata salt lite", "tata lite namak"),
        ),
        _sku(
            "MAAZA-250",
            "Maaza Mango Drink 250 ml",
            "Maaza",
            "250 ml",
            2000,
            aliases=("maaza", "maaza 250"),
        ),
        _sku(
            "MAAZA-600",
            "Maaza Mango Drink 600 ml",
            "Maaza",
            "600 ml",
            4000,
            aliases=("maaza 600", "maaza badi bottle"),
        ),
        _sku(
            "FORTUNE-SOY-1L",
            "Fortune Refined Soyabean Oil 1 L",
            "Fortune",
            "1 L",
            14500,
            aliases=("fortune soyabean",),
        ),
        _sku(
            "FORTUNE-MUSTARD-1L",
            "Fortune Kachi Ghani Mustard Oil 1 L",
            "Fortune",
            "1 L",
            17500,
            aliases=("fortune kachi ghani",),
        ),
        _sku(
            "FORTUNE-SUN-1L",
            "Fortune Sunlite Refined Sunflower Oil 1 L",
            "Fortune",
            "1 L",
            16000,
            aliases=("fortune sunflower", "surajmukhi tel fortune"),
        ),
        _sku(
            "LUX-10",
            "Lux Soft Touch Soap 41 g (₹10 pack)",
            "Lux",
            "41 g",
            1000,
            price_point_paise=1000,
            aliases=("lux 10 wala",),
        ),
        _sku(
            "LUX-100",
            "Lux Soft Touch Soap 100 g",
            "Lux",
            "100 g",
            3800,
            aliases=("lux 100 gram", "lux bada sabun"),
        ),
    ]
)


@pytest.fixture(scope="module")
def index() -> CatalogueIndex:
    return CatalogueIndex(CATALOGUE)


@pytest.fixture(scope="module", params=["lexical", "sie"])
def matcher(request: pytest.FixtureRequest, index: CatalogueIndex) -> Matcher:
    """The lexical-only arm and the dense + rerank arm (test doubles for SIE)."""
    if request.param == "lexical":
        return Matcher(index)
    return Matcher(
        CatalogueIndex(CATALOGUE, embedder=HashingEmbedder()), reranker=OverlapReranker()
    )


def _features(result: MatchResult, sku_id: str) -> dict[str, float]:
    return next(c.features for c in result.candidates if c.sku_id == sku_id)


def _said(index: CatalogueIndex, text: str, sku_id: str) -> float:
    entry = index.get(sku_id)
    assert entry is not None
    return float(index.word_scores(text).said[entry.position])


class TestProductNouns:
    def test_a_hindi_noun_is_explained_by_the_english_word_in_the_name(
        self, index: CatalogueIndex
    ) -> None:
        scores = index.word_scores("fortune tel")
        for sku_id in ("FORTUNE-SOY-1L", "FORTUNE-MUSTARD-1L", "FORTUNE-SUN-1L"):
            entry = index.get(sku_id)
            assert entry is not None
            assert scores.weakest[entry.position] == 1.0  # "tel" = "oil"

    def test_a_noun_alias_on_one_sku_no_longer_singles_it_out(self, index: CatalogueIndex) -> None:
        # Lexical arm only: nouns are a lexical cue. A reranker scores the literal alias on its own
        # (the token-overlap double here still prefers "lux bada sabun" for "lux sabun").
        matcher = Matcher(index)
        for text in ("fortune tel", "lux sabun"):
            result = matcher.match(draft(text), SHOP, NO_HISTORY)
            assert result.status is not MatchStatus.MATCHED, text
            assert (
                result.candidates[0].features["weakest"] == result.candidates[1].features["weakest"]
            )

    def test_a_noun_alone_does_not_make_a_match(self, matcher: Matcher) -> None:
        result = matcher.match(draft("tata tel"), SHOP, NO_HISTORY)  # no Tata oil in stock
        assert result.status is MatchStatus.NO_MATCH


class TestUnsaid:
    def test_said_is_full_for_a_name_the_buyer_wrote_and_low_for_a_line_extension(
        self, index: CatalogueIndex
    ) -> None:
        assert _said(index, "tata namak", "SALT-1KG") == 1.0
        assert _said(index, "tata namak", "SALT-LITE-1KG") < SAID_IN_FULL  # "lite" left out
        assert _said(index, "parle g", "PG-10") == 1.0
        assert _said(index, "parle g", "PG-GOLD-10") < SAID_IN_FULL  # "gold" left out

    def test_said_is_shared_by_the_pack_sizes_of_one_product(self, index: CatalogueIndex) -> None:
        # The bare alias "maaza" is filed under the 250 ml pack only.
        assert _said(index, "maaza", "MAAZA-600") == _said(index, "maaza", "MAAZA-250") == 1.0

    def test_the_plain_product_wins_over_a_line_extension_at_the_same_price(
        self, matcher: Matcher
    ) -> None:
        result = matcher.match(draft("parle g 10 wala"), SHOP, NO_HISTORY)
        assert result.status is MatchStatus.MATCHED, result
        assert result.sku_id == "PG-10"
        gold = _features(result, "PG-GOLD-10")
        assert gold["price_agree"] == 1.0  # the price point cannot split these two
        assert gold["unsaid"] < 0.0

    def test_text_naming_the_plain_product_beats_history_of_the_extension(
        self, matcher: Matcher
    ) -> None:
        history = history_of({"PG-GOLD-10": 6})
        result = matcher.match(draft("पारले जी 10 वाला"), SHOP, history)
        assert result.status is MatchStatus.MATCHED, result
        assert result.sku_id == "PG-10"

    @pytest.mark.parametrize(
        ("text", "sku_id"),
        [("tata namak", "SALT-1KG"), ("tata lite namak", "SALT-LITE-1KG")],
    )
    def test_each_salt_is_matched_when_named(self, matcher: Matcher, text: str, sku_id: str):
        result = matcher.match(draft(text), SHOP, NO_HISTORY)
        assert result.status is MatchStatus.MATCHED, result
        assert result.sku_id == sku_id

    def test_pack_sizes_of_one_product_are_not_split_by_a_bare_alias(self, matcher: Matcher):
        result = matcher.match(draft("maaza"), SHOP, NO_HISTORY)
        assert result.status is not MatchStatus.MATCHED, result
        assert {c.sku_id for c in result.candidates[:2]} == {"MAAZA-250", "MAAZA-600"}
        assert _features(result, "MAAZA-250")["unsaid"] == 0.0
        assert _features(result, "MAAZA-600")["unsaid"] == 0.0

    def test_unsaid_is_silent_when_no_name_was_said_in_full(self, matcher: Matcher) -> None:
        result = matcher.match(draft("fortune"), SHOP, NO_HISTORY)
        assert result.candidates
        assert all(c.features["unsaid"] == 0.0 for c in result.candidates)
