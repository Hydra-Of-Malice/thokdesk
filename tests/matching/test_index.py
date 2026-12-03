"""CatalogueIndex: what gets indexed and the ranges of every score it returns."""

from __future__ import annotations

import numpy as np
import pytest

from tests.matching.support import CATALOGUE, BrokenProvider, HashingEmbedder
from thokdesk.matching import CatalogueIndex
from thokdesk.providers.base import ProviderError


def test_inactive_skus_are_not_indexed(index: CatalogueIndex):
    assert index.get("NIRMA-OLD-1KG") is None
    assert index.get("SURF-EW-1KG") is not None
    assert len(index.entries) == sum(1 for s in CATALOGUE.skus if s.active)
    assert index.exact_alias("nirma") == set()


def test_exact_alias_is_shared_by_twins(index: CatalogueIndex):
    assert index.exact_alias("surf") == {"SURF-EW-500", "SURF-EW-1KG"}
    assert index.exact_alias("टाटा नमक") == {"TATA-SALT-1KG"}
    assert index.exact_alias("parle g") == {"PARLEG-70", "PARLEG-250"}


def test_entries_carry_pack_and_price(index: CatalogueIndex):
    entry = index.get("FORTUNE-SUN-1L")
    assert entry is not None
    assert entry.pack_amount == 1000.0
    assert entry.price_paise == entry.sku.mrp_paise  # no price point: falls back to MRP
    parle = index.get("PARLEG-70")
    assert parle is not None
    assert parle.price_paise == 500


def test_scores_are_per_sku_and_in_unit_interval(index: CatalogueIndex):
    fuzzy = index.fuzzy_scores("surf excel")
    words = index.word_scores("surf excel")
    for scores in (fuzzy, words.coverage, words.weakest, words.phonetic):
        assert scores.shape == (len(index.entries),)
        assert np.all((scores >= 0.0) & (scores <= 1.0))
    surf = index.get("SURF-EW-1KG")
    assert surf is not None
    assert words.coverage[surf.position] == 1.0


def test_word_scores_do_not_reward_an_unexplained_word(index: CatalogueIndex):
    maggi = index.get("MAGGI-70")
    assert maggi is not None
    plain = index.word_scores("maggi")
    extra = index.word_scores("maggi ketchup")
    assert plain.weakest[maggi.position] == 1.0
    assert extra.weakest[maggi.position] < 0.6
    assert index.fuzzy_scores("maggi ketchup")[maggi.position] > 0.9  # token_set alone is fooled


def test_empty_query_scores_zero(index: CatalogueIndex):
    assert not index.fuzzy_scores("").any()
    assert not index.word_scores("").coverage.any()
    assert index.dense_scores("anything") is None  # no embedder


def test_dense_scores_cover_both_scripts(dense_index: CatalogueIndex):
    assert dense_index.has_dense
    tata = dense_index.get("TATA-SALT-1KG")
    assert tata is not None
    for query in ("tata namak", "टाटा नमक"):
        scores = dense_index.dense_scores(query)
        assert scores is not None
        assert np.all((scores >= 0.0) & (scores <= 1.0))
        assert int(np.argmax(scores)) == tata.position


def test_embedder_failure_at_build_time_raises():
    with pytest.raises(ProviderError):
        CatalogueIndex(CATALOGUE, embedder=BrokenProvider())


def test_documents_include_aliases_in_both_scripts():
    index = CatalogueIndex(CATALOGUE, embedder=HashingEmbedder(dims=64))
    entry = index.get("TATA-SALT-1KG")
    assert entry is not None
    assert "tata namak" in entry.document
    assert "टाटा नमक" in entry.document
