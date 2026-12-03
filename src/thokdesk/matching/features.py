"""Per-candidate features: the calibrator's inputs and the evidence shown with every match.

Every feature is a float and reads 0 when its signal carries no information (no embedder, no pack
size written, no history...), so a missing signal never counts against a candidate. They are listed
in ``FEATURE_NAMES`` order:

=================== ==========================================================================
``fuzzy``           mean of rapidfuzz ``token_set_ratio`` and ``WRatio`` (best surface), 0-1
``coverage``        how much of the buyer's text this SKU explains (see ``index.WordScores``), 0-1
``weakest``         explanation of the buyer's worst-explained word, 0-1. Low when the text has a
                    word the SKU cannot account for ("maggi *ketchup*")
``phonetic``        share of the buyer's words whose sound key this SKU has, 0-1 (both scripts)
``alias_exact``     1 if the cleaned text equals a name/alias of this SKU
``learned_alias``   1 if the text equals one of this shop's learned phrases for this SKU
``buyer_code``      1 if the shop's own item code points at this SKU
``dense``           embedding cosine (best document) minus 0.5, so -0.5..0.5; 0 without an embedder
``rerank``          reranker relevance (mapped to 0-1) minus 0.5; 0 without a reranker
``history_ordered`` 1 if this shop has ordered this SKU before
``history_share``   this SKU's share of the shop's past orders among the candidates, 0-1
``pack_agree``      +1 written pack size equals the SKU's, -1 differs, 0 not written
``price_agree``     +1 / -1 / 0 for a written price point ("₹5 wala") vs the SKU's. If no
                    candidate meets the price, the cue counts as 0 for all: "12 wala box" may be
                    a pack count, not a price
``variant_agree``   +1 every flavour/colour word written fits this SKU, -1 none fits, 0 mixed or
                    none written
``unsaid``          how far this SKU's best-said name falls short of the best-said candidate's
                    (``index.WordScores.said``), -1..0. Only when some candidate's name was said
                    in full (``SAID_IN_FULL``); otherwise 0 for all, because below that the
                    differences are spelling noise. "tata namak" says Tata Salt's alias "tata
                    namak" in full, but every name of Tata Salt Lite has "lite": Lite reads -0.75
=================== ==========================================================================
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from thokdesk.domain.customers import CustomerHistory
from thokdesk.matching.cues import QueryCues
from thokdesk.matching.index import CatalogueIndex, IndexedSku

FEATURE_NAMES: tuple[str, ...] = (
    "fuzzy",
    "coverage",
    "weakest",
    "phonetic",
    "alias_exact",
    "learned_alias",
    "buyer_code",
    "dense",
    "rerank",
    "history_ordered",
    "history_share",
    "pack_agree",
    "price_agree",
    "variant_agree",
    "unsaid",
)
"""Calibrator inputs. A saved calibrator stores its own list, so it survives reordering here."""

MODEL_SCORE_CENTRE = 0.5
"""Dense and rerank scores are centred here: a middling model score is neither for nor against."""

HISTORY_FEATURES: tuple[str, ...] = ("learned_alias", "history_ordered", "history_share")
"""Features that come from the shop's own past orders (used to explain a match "from history")."""

SAID_IN_FULL = 0.8
"""``unsaid`` speaks only when some candidate has a name the buyer's words say at least this fully.
Below it every candidate has a word the buyer left out, and partial spelling credit ("fortune" vs
"kurkure") would rank them on noise."""


@dataclass(frozen=True)
class Signals:
    """Raw retrieval signals gathered for one candidate SKU before feature building."""

    entry: IndexedSku
    fuzzy: float
    coverage: float
    weakest: float
    phonetic: float
    said: float  # how fully the buyer's words say this SKU's best name (``WordScores.said``)
    dense: float | None = None  # cosine in [0, 1]; None without an embedder
    rerank: float | None = None  # relevance in [0, 1]; None without a reranker
    alias_exact: bool = False
    learned_alias: bool = False
    buyer_code: bool = False


def _pack_agree(cues: QueryCues, entry: IndexedSku) -> float:
    if cues.pack_amount is None or entry.pack_amount is None:
        return 0.0
    same = abs(cues.pack_amount - entry.pack_amount) <= 0.01 * entry.pack_amount
    return 1.0 if same else -1.0


def _centred(score: float | None) -> float:
    return 0.0 if score is None else score - MODEL_SCORE_CENTRE


def _variant_agree(cues: QueryCues, entry: IndexedSku, vocab: frozenset[str]) -> float:
    written = cues.keys & vocab
    if not written:
        return 0.0
    fits = len(written & entry.keys)
    if fits == len(written):
        return 1.0
    return -1.0 if fits == 0 else 0.0


def build_features(
    signals: Sequence[Signals],
    cues: QueryCues,
    index: CatalogueIndex,
    history: CustomerHistory,
) -> list[dict[str, float]]:
    """Feature dicts for ``signals``, in the same order. ``history_share``, ``price_agree`` and
    ``unsaid`` compare candidates with each other, so the whole list is built at once."""
    times = [
        item.times_ordered if (item := history.items.get(s.entry.sku.sku_id)) else 0
        for s in signals
    ]
    total_times = sum(times)
    price_met = cues.price_paise is not None and any(
        s.entry.price_paise == cues.price_paise for s in signals
    )
    best_said = max((s.said for s in signals), default=0.0)
    said_in_full = best_said >= SAID_IN_FULL
    rows: list[dict[str, float]] = []
    for s, sku_times in zip(signals, times, strict=True):
        price = 0.0
        if price_met:
            price = 1.0 if s.entry.price_paise == cues.price_paise else -1.0
        rows.append(
            {
                "fuzzy": s.fuzzy,
                "coverage": s.coverage,
                "weakest": s.weakest,
                "phonetic": s.phonetic,
                "alias_exact": float(s.alias_exact),
                "learned_alias": float(s.learned_alias),
                "buyer_code": float(s.buyer_code),
                "dense": _centred(s.dense),
                "rerank": _centred(s.rerank),
                "history_ordered": float(sku_times > 0),
                "history_share": sku_times / total_times if total_times else 0.0,
                "pack_agree": _pack_agree(cues, s.entry),
                "price_agree": price,
                "variant_agree": _variant_agree(cues, s.entry, index.variant_vocab),
                "unsaid": s.said - best_said if said_in_full else 0.0,
            }
        )
    return rows
