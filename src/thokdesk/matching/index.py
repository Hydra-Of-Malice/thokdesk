"""``CatalogueIndex``: every lookup structure the matcher needs, built once per catalogue.

For each active SKU the index keeps:

* surfaces: the cleaned name, "brand variant" and every alias (Roman and Devanagari). They feed the
  exact-alias map, the rapidfuzz scores, and a word pool (words plus their sound keys) used for
  directional word-coverage and phonetic scores;
* a document, "brand name variant pack_size | alias | alias ...", for the reranker, plus a
  Devanagari-only document when the SKU has Devanagari aliases. With an ``Embedder`` both documents
  are embedded, so a query in either script has a same-script document to land on;
* the pack size in grams/millilitres, the price point, and word keys for variant agreement.

Inactive SKUs are left out, so they can never be matched.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from rapidfuzz import fuzz, process

from thokdesk.domain.catalogue import Catalogue, Sku
from thokdesk.domain.enums import Script
from thokdesk.matching.cues import (
    COLOUR_SYNONYMS,
    clean,
    name_text,
    parse_pack_amount,
    sound_key,
    word_key,
    word_keys,
)
from thokdesk.parsing.text import detect_script
from thokdesk.providers.base import Embedder

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.intp]

SHORT_KEY_CREDIT = 0.75
"""Credit for a sound-key hit on a key under 3 letters between words that do not look alike
("ji" vs "g", "tata" vs "teeth")."""


@dataclass(frozen=True)
class IndexedSku:
    """One active SKU plus the values derived from it at index time."""

    sku: Sku
    position: int  # row in the score arrays the index returns
    document: str  # text shown to the reranker (and embedded)
    pack_amount: float | None  # grams / millilitres parsed from ``sku.pack_size``
    price_paise: int  # ``price_point_paise``, falling back to MRP
    keys: frozenset[str]  # word keys of the name, variant and aliases
    variant_keys: frozenset[str]  # word keys of ``sku.variant`` only


@dataclass(frozen=True)
class WordScores:
    """How well each SKU explains the buyer's words (arrays indexed by ``IndexedSku.position``).

    A query word is *explained* by a SKU to the degree of its best ``fuzz.ratio`` against the SKU's
    words, or by a ``sound_key`` hit. A hit earns full credit when the key has 3+ letters or the
    words also look alike (ratio >= 0.5, "aata"/"atta"); otherwise ``SHORT_KEY_CREDIT``, because
    two-consonant skeletons collide ("tata" and "teeth" are both "tt"). This is a Monge-Elkan style
    score: directional, so unlike ``token_set_ratio`` it does not reward a query that merely
    *contains* a short alias ("maggi ketchup" vs "maggi").
    """

    coverage: FloatArray  # mean explanation over query words
    weakest: FloatArray  # explanation of the worst-explained query word
    phonetic: FloatArray  # mean sound-key credit over query words


class _WordPool:
    """Words and sound keys owned by each SKU."""

    def __init__(self, words_per_sku: Sequence[set[str]]) -> None:
        self._size = len(words_per_sku)
        self._vocab = sorted(set().union(*words_per_sku)) if words_per_sku else []
        slot = {word: i for i, word in enumerate(self._vocab)}
        pairs = [(slot[w], sku) for sku, words in enumerate(words_per_sku) for w in words]
        self._pair_word: IntArray = np.asarray([p[0] for p in pairs], dtype=np.intp)
        self._pair_sku: IntArray = np.asarray([p[1] for p in pairs], dtype=np.intp)
        self._sound_owners: dict[str, list[int]] = {}
        for sku, words in enumerate(words_per_sku):
            for key in {sound_key(w) for w in words}:
                self._sound_owners.setdefault(key, []).append(sku)

    def scores(self, query_words: Sequence[str]) -> WordScores:
        """``WordScores`` for ``query_words`` (all zeros when there are none)."""
        if not query_words or not self._vocab:
            zeros = np.zeros(self._size, dtype=np.float64)
            return WordScores(coverage=zeros, weakest=zeros, phonetic=zeros)
        n_words = len(query_words)
        sims = process.cdist(list(query_words), self._vocab, scorer=fuzz.ratio) / 100.0
        spelled = np.zeros((n_words, self._size), dtype=np.float64)
        rows = np.repeat(np.arange(n_words), len(self._pair_sku))
        cols = np.tile(self._pair_sku, n_words)
        np.maximum.at(spelled, (rows, cols), sims[:, self._pair_word].ravel())
        keys = [sound_key(word) for word in query_words]
        hits = np.zeros((n_words, self._size), dtype=bool)
        for row, key in enumerate(keys):
            hits[row, self._sound_owners.get(key, [])] = True
        distinctive = np.array([len(key) >= 3 for key in keys])[:, None] | (spelled >= 0.5)
        sounded = hits * np.where(distinctive, 1.0, SHORT_KEY_CREDIT)
        explained = np.maximum(spelled, sounded)
        return WordScores(
            coverage=explained.mean(axis=0),
            weakest=explained.min(axis=0),
            phonetic=sounded.mean(axis=0),
        )


def _surfaces(sku: Sku) -> list[str]:
    raw = [sku.name, *sku.aliases]
    if sku.variant:
        raw.append(f"{sku.brand} {sku.variant}")
    unique: dict[str, None] = {}
    for text in raw:
        name = name_text(clean(text))
        if name:
            unique[name] = None
    return list(unique)


def _documents(sku: Sku) -> tuple[str, str | None]:
    head = " ".join(part for part in (sku.brand, sku.name, sku.variant, sku.pack_size) if part)
    devanagari = [a for a in sku.aliases if detect_script(a) is Script.DEVANAGARI]
    return " | ".join([head, *sku.aliases]), (" | ".join(devanagari) if devanagari else None)


def _indexed(sku: Sku, position: int, surfaces: list[str], document: str) -> IndexedSku:
    return IndexedSku(
        sku=sku,
        position=position,
        document=document,
        pack_amount=parse_pack_amount(clean(sku.pack_size)),
        price_paise=sku.price_point_paise or sku.mrp_paise,
        keys=frozenset().union(*(word_keys(s) for s in surfaces)),
        variant_keys=word_keys(name_text(clean(sku.variant or ""))),
    )


def _unit_rows(matrix: FloatArray) -> FloatArray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0.0, 1.0, norms)


class CatalogueIndex:
    """Alias, fuzzy, phonetic and (optionally) dense indexes over the active catalogue."""

    def __init__(self, catalogue: Catalogue, *, embedder: Embedder | None = None) -> None:
        """Index the active SKUs of ``catalogue``; embed their documents if ``embedder`` is given.

        Raises ``ProviderError`` if the embedder fails: a half-built dense index is worse than none.
        """
        self.embedder = embedder
        entries: list[IndexedSku] = []
        self._alias_map: dict[str, set[str]] = {}
        self._surfaces: list[str] = []
        surface_owner: list[int] = []
        documents: list[str] = []
        document_owner: list[int] = []
        words: list[set[str]] = []

        for sku in (s for s in catalogue.skus if s.active):
            position = len(entries)
            main_doc, devanagari_doc = _documents(sku)
            sku_surfaces = _surfaces(sku)
            entries.append(_indexed(sku, position, sku_surfaces, main_doc))
            for surface in sku_surfaces:
                self._alias_map.setdefault(surface, set()).add(sku.sku_id)
                self._surfaces.append(surface)
                surface_owner.append(position)
            words.append({w for s in sku_surfaces for w in s.split()})
            for doc in (main_doc, devanagari_doc):
                if doc:
                    documents.append(doc)
                    document_owner.append(position)

        self.entries: tuple[IndexedSku, ...] = tuple(entries)
        self._by_id = {e.sku.sku_id: e for e in self.entries}
        self._surface_owner: IntArray = np.asarray(surface_owner, dtype=np.intp)
        self._document_owner: IntArray = np.asarray(document_owner, dtype=np.intp)
        self._words = _WordPool(words)
        self._doc_matrix: FloatArray | None = None
        if embedder is not None and documents:
            vectors = embedder.embed(documents, kind="document")
            self._doc_matrix = _unit_rows(np.asarray(vectors, dtype=np.float64))
        colours = frozenset(word_key(c) for c in COLOUR_SYNONYMS.values())
        self.variant_vocab: frozenset[str] = colours.union(*(e.variant_keys for e in self.entries))

    @property
    def has_dense(self) -> bool:
        """True when the index holds embedded documents."""
        return self._doc_matrix is not None

    def get(self, sku_id: str) -> IndexedSku | None:
        """The indexed entry for ``sku_id``, or None if unknown or inactive."""
        return self._by_id.get(sku_id)

    def exact_alias(self, name: str) -> set[str]:
        """SKU ids whose cleaned name or alias equals the cleaned query name exactly."""
        return set(self._alias_map.get(name, ()))

    def _best_per_sku(self, scores: FloatArray, owner: IntArray) -> FloatArray:
        best = np.zeros(len(self.entries), dtype=np.float64)
        np.maximum.at(best, owner, scores)
        return best

    def fuzzy_scores(self, name: str) -> FloatArray:
        """Per-SKU fuzzy similarity in [0, 1]: mean of rapidfuzz ``token_set_ratio`` and
        ``WRatio``, maximised over the SKU's surfaces."""
        if not name or not self._surfaces:
            return np.zeros(len(self.entries), dtype=np.float64)
        token_set = process.cdist([name], self._surfaces, scorer=fuzz.token_set_ratio)[0]
        weighted = process.cdist([name], self._surfaces, scorer=fuzz.WRatio)[0]
        combined = (token_set.astype(np.float64) + weighted.astype(np.float64)) / 200.0
        return self._best_per_sku(combined, self._surface_owner)

    def word_scores(self, name: str) -> WordScores:
        """Per-SKU word coverage, weakest-word and phonetic scores for the cleaned query name."""
        return self._words.scores(name.split())

    def dense_scores(self, text: str) -> FloatArray | None:
        """Per-SKU cosine similarity (best document), clipped to [0, 1]; None without embedder.

        Raises ``ProviderError`` if the embedder fails; the matcher decides how to degrade.
        """
        if self._doc_matrix is None or self.embedder is None or not text:
            return None
        query = np.asarray(self.embedder.embed([text], kind="query")[0], dtype=np.float64)
        norm = np.linalg.norm(query)
        if norm == 0.0:
            return np.zeros(len(self.entries), dtype=np.float64)
        cosine = np.clip(self._doc_matrix @ (query / norm), 0.0, 1.0)
        return self._best_per_sku(cosine, self._document_owner)
