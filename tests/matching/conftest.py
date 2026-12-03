"""Session fixtures: indexes and matchers for the "without SIE" and "with SIE" arms."""

from __future__ import annotations

import pytest

from tests.matching.support import CATALOGUE, HashingEmbedder, OverlapReranker
from thokdesk.matching import CatalogueIndex, Matcher


@pytest.fixture(scope="session")
def index() -> CatalogueIndex:
    """Lexical-only index (the "without SIE" arm)."""
    return CatalogueIndex(CATALOGUE)


@pytest.fixture(scope="session")
def dense_index() -> CatalogueIndex:
    """Index with the hashing embedder (stands in for SIE dense retrieval)."""
    return CatalogueIndex(CATALOGUE, embedder=HashingEmbedder())


@pytest.fixture(scope="session")
def matcher(index: CatalogueIndex) -> Matcher:
    """Lexical-only matcher with the hand-set calibrator."""
    return Matcher(index)


@pytest.fixture(scope="session")
def sie_matcher(dense_index: CatalogueIndex) -> Matcher:
    """Matcher with dense retrieval and a reranker (test doubles for SIE)."""
    return Matcher(dense_index, reranker=OverlapReranker())
