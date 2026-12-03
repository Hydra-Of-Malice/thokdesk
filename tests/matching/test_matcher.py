"""Matcher behaviour on the cases the rubric names, in both arms (without and with SIE doubles)."""

from __future__ import annotations

import logging

import pytest

from tests.matching.support import (
    CATALOGUE,
    NO_HISTORY,
    SHOP,
    BrokenProvider,
    LogitReranker,
    QueryFailingEmbedder,
    draft,
    history_of,
)
from thokdesk.domain import MatchResult, MatchStatus, ReasonCode
from thokdesk.matching import (
    FEATURE_NAMES,
    MAX_CANDIDATES,
    NEVER_ACCEPT,
    CatalogueIndex,
    Matcher,
)


@pytest.fixture(params=["matcher", "sie_matcher"])
def any_matcher(request: pytest.FixtureRequest) -> Matcher:
    """Each test runs against the lexical-only arm and the dense + rerank arm."""
    return request.getfixturevalue(request.param)


def _top_two(result: MatchResult) -> set[str]:
    return {c.sku_id for c in result.candidates[:2]}


def assert_matched(result: MatchResult, sku_id: str, reason: ReasonCode) -> None:
    """MATCHED to ``sku_id`` for ``reason``, with a confidence above the default threshold."""
    assert result.status is MatchStatus.MATCHED, result
    assert result.sku_id == sku_id
    assert result.reason_codes == [reason]
    assert result.confidence >= 0.8
    assert result.candidates[0].sku_id == sku_id


@pytest.mark.parametrize(
    ("text", "sku_id"),
    [
        ("tata namak", "TATA-SALT-1KG"),
        ("amul makhan", "AMUL-BUTTER-100"),
        ("surf excel 1kg", "SURF-EW-1KG"),
        ("kurkure masala ladi", "KURKURE-MASALA-22"),
    ],
)
def test_exact_alias(any_matcher: Matcher, text: str, sku_id: str):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert_matched(result, sku_id, ReasonCode.MATCHED_HIGH_CONFIDENCE)
    assert result.candidates[0].features["alias_exact"] == 1.0


@pytest.mark.parametrize(
    ("text", "sku_id"),
    [
        ("kolget", "COLGATE-100"),
        ("ashirwad aata", "AASHIRVAAD-5KG"),
        ("sarf exel 1kg", "SURF-EW-1KG"),
        ("forchun sunflower 5 litre", "FORTUNE-SUN-5L"),
    ],
)
def test_misspelling(any_matcher: Matcher, text: str, sku_id: str):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert_matched(result, sku_id, ReasonCode.MATCHED_HIGH_CONFIDENCE)
    assert result.candidates[0].features["alias_exact"] == 0.0


@pytest.mark.parametrize(
    ("text", "sku_id", "twin"),
    [
        ("parley ji 5 wala", "PARLEG-70", "PARLEG-250"),
        ("parle g 20 wala", "PARLEG-250", "PARLEG-70"),
    ],
)
def test_phonetic_with_price_point_splits_twins(
    any_matcher: Matcher, text: str, sku_id: str, twin: str
):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert_matched(result, sku_id, ReasonCode.MATCHED_HIGH_CONFIDENCE)
    features = {c.sku_id: c.features for c in result.candidates}
    assert features[sku_id]["phonetic"] == 1.0
    assert features[sku_id]["price_agree"] == 1.0
    assert features[twin]["price_agree"] == -1.0


def test_upstream_price_point_field_is_used(matcher: Matcher):
    result = matcher.match(draft("parle g", price_point_paise=500), SHOP, NO_HISTORY)
    assert_matched(result, "PARLEG-70", ReasonCode.MATCHED_HIGH_CONFIDENCE)


def test_price_cue_no_candidate_meets_is_ignored(matcher: Matcher):
    """'12 wala' may be a pack count; with no ₹12 SKU it must not count against anything."""
    result = matcher.match(draft("maggi 12 wala"), SHOP, NO_HISTORY)
    assert all(c.features["price_agree"] == 0.0 for c in result.candidates)
    assert_matched(result, "MAGGI-70", ReasonCode.MATCHED_HIGH_CONFIDENCE)


@pytest.mark.parametrize(
    ("text", "sku_id"),
    [
        ("वो लाल वाला बिस्कुट", "PARLEG-GOLD-1KG"),
        ("टाटा नमक", "TATA-SALT-1KG"),
        ("कोलगेट", "COLGATE-100"),
        ("कुरकुरे मसाला", "KURKURE-MASALA-22"),
    ],
)
def test_devanagari_alias(any_matcher: Matcher, text: str, sku_id: str):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert_matched(result, sku_id, ReasonCode.MATCHED_HIGH_CONFIDENCE)


def test_buyer_code_field(any_matcher: Matcher):
    line = draft("Surf Excel 1kg", buyer_item_code="MS-0457")
    result = any_matcher.match(line, SHOP, NO_HISTORY)
    assert_matched(result, "SURF-EW-1KG", ReasonCode.MATCHED_BUYER_CODE)
    assert result.candidates[0].features["buyer_code"] == 1.0


@pytest.mark.parametrize("text", ["MS-0457", "ms0457", "MS-0457 surf"])
def test_buyer_code_in_text(any_matcher: Matcher, text: str):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert_matched(result, "SURF-EW-1KG", ReasonCode.MATCHED_BUYER_CODE)


def test_buyer_code_for_inactive_sku_is_ignored(matcher: Matcher):
    result = matcher.match(draft("MS-0999"), SHOP, NO_HISTORY)
    assert result.status is MatchStatus.NO_MATCH
    assert all(c.sku_id != "NIRMA-OLD-1KG" for c in result.candidates)


def test_buyer_code_contradicting_text_is_asked_not_guessed(any_matcher: Matcher):
    line = draft("tata salt", buyer_item_code="MS-0457")
    result = any_matcher.match(line, SHOP, NO_HISTORY)
    assert result.status in (MatchStatus.AMBIGUOUS, MatchStatus.NO_MATCH)
    assert result.sku_id is None
    assert _top_two(result) == {"SURF-EW-1KG", "TATA-SALT-1KG"}


def test_learned_alias(any_matcher: Matcher):
    history = history_of({}, {"neela packet": "LAYS-MAGIC-26"})
    result = any_matcher.match(draft("neela packet"), SHOP, history)
    assert_matched(result, "LAYS-MAGIC-26", ReasonCode.MATCHED_FROM_HISTORY)
    assert result.candidates[0].features["learned_alias"] == 1.0


def test_learned_alias_for_a_bare_price_point(any_matcher: Matcher):
    history = history_of({}, {"5 wala": "PARLEG-70"})
    result = any_matcher.match(draft("5 wala"), SHOP, history)
    assert_matched(result, "PARLEG-70", ReasonCode.MATCHED_FROM_HISTORY)
    plain = any_matcher.match(draft("5 wala"), SHOP, NO_HISTORY)
    assert plain.status is MatchStatus.NO_MATCH


@pytest.mark.parametrize(
    ("text", "twins"),
    [
        ("surf", {"SURF-EW-500", "SURF-EW-1KG"}),
        ("fortune 1L", {"FORTUNE-SUN-1L", "FORTUNE-SOYA-1L"}),
        ("good day", {"GOODDAY-CASHEW-75", "GOODDAY-BUTTER-75"}),
        ("kurkure", {"KURKURE-MASALA-22", "KURKURE-CHUTNEY-22"}),
    ],
)
def test_near_twins_without_a_cue_are_ambiguous(any_matcher: Matcher, text: str, twins: set[str]):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert result.status is MatchStatus.AMBIGUOUS
    assert result.sku_id is None
    assert result.reason_codes == [ReasonCode.AMBIGUOUS_MATCH]
    assert _top_two(result) == twins
    assert result.confidence < 0.8


@pytest.mark.parametrize(
    ("text", "ordered", "twin"),
    [
        ("surf", "SURF-EW-1KG", "SURF-EW-500"),
        ("surf", "SURF-EW-500", "SURF-EW-1KG"),
        ("fortune 1L", "FORTUNE-SUN-1L", "FORTUNE-SOYA-1L"),
    ],
)
def test_history_breaks_a_tie(any_matcher: Matcher, text: str, ordered: str, twin: str):
    result = any_matcher.match(draft(text), SHOP, history_of({ordered: 10}))
    assert_matched(result, ordered, ReasonCode.MATCHED_FROM_HISTORY)
    features = {c.sku_id: c.features for c in result.candidates}
    assert features[ordered]["history_ordered"] == 1.0
    assert features[twin]["history_ordered"] == 0.0


def test_history_of_both_twins_does_not_force_a_match(matcher: Matcher):
    history = history_of({"SURF-EW-1KG": 9, "SURF-EW-500": 1})
    result = matcher.match(draft("surf"), SHOP, history)
    assert result.status is not MatchStatus.MATCHED
    assert result.candidates[0].sku_id == "SURF-EW-1KG"


@pytest.mark.parametrize(
    ("text", "sku_id"),
    [
        ("surf 1kg", "SURF-EW-1KG"),
        ("surf 500g", "SURF-EW-500"),
        ("fortune sunflower 5L", "FORTUNE-SUN-5L"),
        ("lays neela", "LAYS-MAGIC-26"),
        ("lays blue", "LAYS-MAGIC-26"),
        ("lays peela", "LAYS-CLASSIC-26"),
        ("good day butter", "GOODDAY-BUTTER-75"),
        ("kurkure hari chutney", "KURKURE-CHUTNEY-22"),
    ],
)
def test_pack_and_variant_cues_split_twins(any_matcher: Matcher, text: str, sku_id: str):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert_matched(result, sku_id, ReasonCode.MATCHED_HIGH_CONFIDENCE)


@pytest.mark.parametrize(
    "text", ["Nutella", "maggi ketchup", "surf excel matic", "nirma", "5 wala", "", "bhaiya bhejo"]
)
def test_out_of_catalogue_is_no_match(any_matcher: Matcher, text: str):
    result = any_matcher.match(draft(text), SHOP, NO_HISTORY)
    assert result.status is MatchStatus.NO_MATCH
    assert result.sku_id is None
    assert result.reason_codes == [ReasonCode.NO_MATCH]
    assert result.confidence < 0.5
    assert all(c.sku_id != "NIRMA-OLD-1KG" for c in result.candidates)


def test_unit_missing_when_sku_sells_in_several_units(any_matcher: Matcher):
    result = any_matcher.match(draft("surf 1kg", unit=None), SHOP, NO_HISTORY)
    assert result.status is MatchStatus.UNIT_MISSING
    assert result.sku_id == "SURF-EW-1KG"
    assert result.reason_codes == [ReasonCode.MATCHED_HIGH_CONFIDENCE, ReasonCode.UNIT_MISSING]
    strip = any_matcher.match(draft("kurkure masala", unit=None), SHOP, NO_HISTORY)
    assert strip.status is MatchStatus.UNIT_MISSING


def test_no_unit_is_fine_when_the_sku_sells_by_case_only(any_matcher: Matcher):
    result = any_matcher.match(draft("tata namak", unit=None), SHOP, NO_HISTORY)
    assert_matched(result, "TATA-SALT-1KG", ReasonCode.MATCHED_HIGH_CONFIDENCE)


def test_unit_missing_is_only_for_clear_matches(matcher: Matcher):
    result = matcher.match(draft("surf", unit=None), SHOP, NO_HISTORY)
    assert result.status is MatchStatus.AMBIGUOUS


def test_candidates_are_ranked_capped_and_carry_all_features(any_matcher: Matcher):
    result = any_matcher.match(draft("masala"), SHOP, NO_HISTORY)
    scores = [c.score for c in result.candidates]
    assert 0 < len(result.candidates) <= MAX_CANDIDATES
    assert scores == sorted(scores, reverse=True)
    assert result.confidence == scores[0]
    for candidate in result.candidates:
        assert tuple(candidate.features) == FEATURE_NAMES


TEXTS = [
    "parle ji 5 wala",
    "surf 1kg",
    "surf",
    "kurkure masala ladi",
    "वो लाल वाला बिस्कुट",
    "fortune 1L",
    "MS-0457",
    "Nutella",
    "masala",
    "tata",
    "",
    "₹5",
    "1kg",
    "zzzz qqqq",
]


@pytest.mark.parametrize("text", TEXTS)
def test_confidence_is_a_probability(any_matcher: Matcher, text: str):
    for history in (NO_HISTORY, history_of({"SURF-EW-1KG": 3, "PARLEG-70": 7})):
        result = any_matcher.match(draft(text), SHOP, history)
        assert 0.0 <= result.confidence <= 1.0
        assert all(0.0 <= c.score <= 1.0 for c in result.candidates)
        assert sum(c.score for c in result.candidates) <= 1.0 + 1e-9


def test_logit_reranker_scores_are_squashed(dense_index: CatalogueIndex):
    matcher = Matcher(dense_index, reranker=LogitReranker())
    for text in TEXTS:
        result = matcher.match(draft(text), SHOP, NO_HISTORY)
        assert 0.0 <= result.confidence <= 1.0
        assert all(-0.5 <= c.features["rerank"] <= 0.5 for c in result.candidates)
    assert matcher.match(draft("tata namak"), SHOP, NO_HISTORY).sku_id == "TATA-SALT-1KG"


def test_provider_failures_degrade_without_raising(caplog: pytest.LogCaptureFixture):
    index = CatalogueIndex(CATALOGUE, embedder=QueryFailingEmbedder())
    matcher = Matcher(index, reranker=BrokenProvider())
    with caplog.at_level(logging.WARNING, logger="thokdesk.matching.matcher"):
        result = matcher.match(draft("tata namak"), SHOP, NO_HISTORY)
    assert_matched(result, "TATA-SALT-1KG", ReasonCode.MATCHED_HIGH_CONFIDENCE)
    assert result.candidates[0].features["dense"] == 0.0
    assert result.candidates[0].features["rerank"] == 0.0
    assert "embedder failed" in caplog.text
    assert "reranker failed" in caplog.text


def test_threshold_above_one_accepts_nothing(index: CatalogueIndex):
    strict = Matcher(index, accept_threshold=NEVER_ACCEPT)
    result = strict.match(draft("tata namak"), SHOP, NO_HISTORY)
    assert result.status is MatchStatus.NO_MATCH
    assert result.reason_codes == [ReasonCode.LOW_MATCH_CONFIDENCE]
    assert result.candidates[0].sku_id == "TATA-SALT-1KG"


@pytest.mark.parametrize(
    "kwargs", [{"accept_threshold": -0.1}, {"ambiguity_margin": -0.1}, {"ambiguity_margin": 1.5}]
)
def test_rejects_bad_thresholds(index: CatalogueIndex, kwargs: dict[str, float]):
    with pytest.raises(ValueError):
        Matcher(index, **kwargs)
