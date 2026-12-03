"""``Matcher``: one draft line -> a catalogue SKU with a calibrated confidence, or an abstention.

Pipeline (see README.md for the diagram):

1. Identifiers first: the shop's buyer item code, then the shop's learned phrases, then exact
   catalogue aliases. These candidates always survive the cut, and their flags become features.
   A recognised code is cut out of the text before name matching.
2. Candidate generation: the best SKUs by fuzzy score, word coverage, phonetic score and (with an
   embedder) dense cosine. Their union, ranked by best signal, keeps ``MAX_CANDIDATES``.
3. Rerank the survivors with the ``Reranker`` if one is given.
4. Build features (``features.build_features``) and score each candidate with the calibrator.
5. Share probability across candidates: with calibrator odds o_i = q_i / (1 - q_i), the
   confidence of candidate i is o_i / (1 + sum_j o_j). The "1" is the odds of "none of these". A
   lone plausible candidate keeps its calibrated probability exactly; near-twins that fit the text
   equally well split it, so neither looks certain.
6. Decide MATCHED / AMBIGUOUS / NO_MATCH from the top two, and turn a clear match into
   UNIT_MISSING when no unit was written and the SKU sells in more than one trade unit. If the
   shop's buyer code or learned phrase names a different SKU from the winner, the line is
   AMBIGUOUS: a conflict between the shop's identifier and its text is asked about, never settled.

A failing embedder or reranker at match time is logged and treated as absent: its feature reads 0
(no evidence either way) and the line is decided on the remaining signals. Nothing is raised.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import replace

import numpy as np
from numpy.typing import NDArray

from thokdesk.domain.catalogue import Sku
from thokdesk.domain.customers import Customer, CustomerHistory
from thokdesk.domain.enums import MatchStatus, ReasonCode
from thokdesk.domain.orders import MatchCandidate, MatchResult, OrderLineDraft
from thokdesk.matching.calibration import Calibrator
from thokdesk.matching.cues import QueryCues, clean, name_text, read_cues
from thokdesk.matching.features import HISTORY_FEATURES, Signals, build_features
from thokdesk.matching.index import CatalogueIndex
from thokdesk.providers.base import ProviderError, Reranker

logger = logging.getLogger(__name__)

MAX_CANDIDATES = 10
"""Candidates kept after the union of all generators (and returned, best first)."""

PLAUSIBLE_FLOOR = 0.5
"""Close top-two candidates are offered as a choice (AMBIGUOUS) only if together they are at least
this likely to hold the answer; a lone candidate at or above it is reported as LOW_MATCH_CONFIDENCE
("did you mean ...?"), below it as NO_MATCH."""

_PER_GENERATOR = 10
_FUZZY_FLOOR = 0.6
_COVERAGE_FLOOR = 0.6
_PHONETIC_FLOOR = 0.5
_NON_CODE_CHARS = re.compile(r"[^0-9A-Z]")


def _code_key(code: str) -> str:
    return _NON_CODE_CHARS.sub("", code.upper())


def _looks_like_code(token: str) -> bool:
    """Codes found inside free text must mix letters and digits, so "100" in "100 g" is not one."""
    key = _code_key(token)
    return any(c.isdigit() for c in key) and any(c.isalpha() for c in key)


def _top(scores: NDArray[np.float64], floor: float) -> set[int]:
    best = np.argsort(-scores, kind="stable")[:_PER_GENERATOR]
    return {int(i) for i in best if scores[i] >= floor and scores[i] > 0.0}


def _to_unit_interval(scores: list[float]) -> list[float]:
    """Reranker scores as 0-1: kept if already there (probabilities), else sigmoid (logits)."""
    if all(0.0 <= s <= 1.0 for s in scores):
        return [float(s) for s in scores]
    return [0.5 * (1.0 + math.tanh(0.5 * s)) for s in scores]


def _share(logits: list[float]) -> list[float]:
    """Turn per-candidate log-odds into probabilities that, with "none of these", sum to 1."""
    if not logits:
        return []
    z = np.asarray(logits, dtype=np.float64)
    shift = max(0.0, float(z.max()))
    weights = np.exp(z - shift)
    return (weights / (math.exp(-shift) + weights.sum())).tolist()


def _pinned_by_shop(candidate: MatchCandidate) -> bool:
    """True if the shop's buyer code or learned phrase names this candidate."""
    return bool(candidate.features["buyer_code"] or candidate.features["learned_alias"])


def _sells_in_several_units(sku: Sku) -> bool:
    return bool(sku.pieces_per_inner or sku.pieces_per_strip)


def _phrase_keys(text: str) -> set[str]:
    cleaned = clean(text)
    return {k for k in (cleaned, name_text(cleaned)) if k}


class Matcher:
    """Matches draft lines against a ``CatalogueIndex`` and abstains when unsure."""

    def __init__(
        self,
        index: CatalogueIndex,
        *,
        reranker: Reranker | None = None,
        calibrator: Calibrator | None = None,
        accept_threshold: float = 0.8,
        ambiguity_margin: float = 0.1,
    ) -> None:
        """Without a ``calibrator`` the documented hand-set prior (``Calibrator.hand_set``) is used.

        A line is MATCHED when the top confidence is >= ``accept_threshold`` and beats the
        runner-up by >= ``ambiguity_margin``. A threshold above 1 accepts nothing.
        """
        if accept_threshold < 0.0 or not 0.0 <= ambiguity_margin <= 1.0:
            raise ValueError("accept_threshold must be >= 0 and ambiguity_margin in [0, 1]")
        self.index = index
        self.reranker = reranker
        self.calibrator = calibrator or Calibrator.hand_set()
        self.accept_threshold = accept_threshold
        self.ambiguity_margin = ambiguity_margin

    def match(
        self, draft: OrderLineDraft, customer: Customer, history: CustomerHistory
    ) -> MatchResult:
        """Match one draft line for ``customer``. Never raises on provider failure."""
        codes, text = self._buyer_codes(draft, customer)
        cues = read_cues(
            text,
            draft.price_point_paise,
            price_points=self.index.price_points,
        )
        learned = self._learned_alias_hits(cues, history)
        aliases = self.index.exact_alias(cues.name) if cues.name else set()
        signals = self._rerank(cues, self._candidates(cues, codes, learned, aliases))
        rows = build_features(signals, cues, self.index, history)
        return self._score(draft, [s.entry.sku.sku_id for s in signals], rows)

    def rescore(self, draft: OrderLineDraft, result: MatchResult) -> MatchResult:
        """Decide ``draft`` again from the candidates of an earlier ``result``.

        Candidate retrieval and features do not depend on the calibrator, so this gives exactly
        what ``match`` would return with this matcher's calibrator and thresholds, without calling
        the embedder or reranker again. ``result`` must come from ``match`` on the same draft,
        customer and history (possibly by a matcher with another calibrator or threshold).
        """
        return self._score(
            draft, [c.sku_id for c in result.candidates], [c.features for c in result.candidates]
        )

    def _score(
        self, draft: OrderLineDraft, sku_ids: list[str], rows: list[dict[str, float]]
    ) -> MatchResult:
        # A fixed order (by SKU id) makes the shares bit-identical between ``match`` and
        # ``rescore``: a dev-chosen threshold can equal a line's confidence exactly.
        pairs = sorted(zip(sku_ids, rows, strict=True), key=lambda pair: pair[0])
        shares = _share([self.calibrator.logit(row) for _, row in pairs])
        ranked = sorted(
            (
                MatchCandidate(sku_id=sku_id, score=share, features=row)
                for (sku_id, row), share in zip(pairs, shares, strict=True)
            ),
            key=lambda c: (-c.score, c.sku_id),
        )
        return self._decide(draft, ranked)

    def _buyer_codes(self, draft: OrderLineDraft, customer: Customer) -> tuple[set[str], str]:
        """SKUs named by the shop's own item codes, and the product text with those codes cut."""
        book = {_code_key(code): sku_id for code, sku_id in customer.buyer_item_codes.items()}
        hits: set[str] = set()
        if draft.buyer_item_code and (sku_id := book.get(_code_key(draft.buyer_item_code))):
            hits.add(sku_id)
        kept: list[str] = []
        for token in draft.product_text.split():
            sku_id = book.get(_code_key(token)) if _looks_like_code(token) else None
            if sku_id:
                hits.add(sku_id)
            else:
                kept.append(token)
        return {s for s in hits if self.index.get(s)}, " ".join(kept)

    def _learned_alias_hits(self, cues: QueryCues, history: CustomerHistory) -> set[str]:
        query = {k for k in (cues.text, cues.name) if k}
        return {
            sku_id
            for phrase, sku_id in history.learned_aliases.items()
            if self.index.get(sku_id) and _phrase_keys(phrase) & query
        }

    def _dense(self, cues: QueryCues) -> NDArray[np.float64] | None:
        try:
            return self.index.dense_scores(cues.text)
        except ProviderError as exc:
            logger.warning("embedder failed, matching without dense retrieval: %s", exc)
            return None

    def _candidates(
        self, cues: QueryCues, codes: set[str], learned: set[str], aliases: set[str]
    ) -> list[Signals]:
        fuzzy = self.index.fuzzy_scores(cues.name)
        words = self.index.word_scores(cues.name)
        dense = self._dense(cues)
        generators = [(fuzzy, _FUZZY_FLOOR), (words.coverage, _COVERAGE_FLOOR)]
        generators.append((words.phonetic, _PHONETIC_FLOOR))
        if dense is not None:
            generators.append((dense, 0.0))
        forced = codes | learned | aliases
        pool = {e.position for sku_id in forced if (e := self.index.get(sku_id))}
        for scores, floor in generators:
            pool |= _top(scores, floor)
        best_signal = np.maximum.reduce([scores for scores, _ in generators])
        entries = sorted(
            (self.index.entries[i] for i in pool),
            key=lambda e: (e.sku.sku_id not in forced, -best_signal[e.position], e.sku.sku_id),
        )[:MAX_CANDIDATES]
        return [
            Signals(
                entry=e,
                fuzzy=float(fuzzy[e.position]),
                coverage=float(words.coverage[e.position]),
                weakest=float(words.weakest[e.position]),
                phonetic=float(words.phonetic[e.position]),
                said=float(words.said[e.position]),
                dense=float(dense[e.position]) if dense is not None else None,
                alias_exact=e.sku.sku_id in aliases,
                learned_alias=e.sku.sku_id in learned,
                buyer_code=e.sku.sku_id in codes,
            )
            for e in entries
        ]

    def _rerank(self, cues: QueryCues, signals: list[Signals]) -> list[Signals]:
        if self.reranker is None or not signals or not cues.text:
            return signals
        try:
            raw = self.reranker.rerank(cues.text, [s.entry.document for s in signals])
        except ProviderError as exc:
            logger.warning("reranker failed, matching without rerank scores: %s", exc)
            return signals
        if len(raw) != len(signals):
            logger.warning("reranker returned %d scores for %d documents", len(raw), len(signals))
            return signals
        return [
            replace(s, rerank=score)
            for s, score in zip(signals, _to_unit_interval(raw), strict=True)
        ]

    def _status(self, ranked: list[MatchCandidate]) -> MatchStatus:
        status = self._status_of([c.score for c in ranked])
        pinned = {c.sku_id for c in ranked if _pinned_by_shop(c)}
        if status is MatchStatus.MATCHED and pinned and ranked[0].sku_id not in pinned:
            return MatchStatus.AMBIGUOUS  # the shop's own code/phrase says otherwise: ask
        return status

    def _status_of(self, probs: list[float]) -> MatchStatus:
        top = probs[0] if probs else 0.0
        runner_up = probs[1] if len(probs) > 1 else 0.0
        close = top - runner_up < self.ambiguity_margin
        if top >= self.accept_threshold and not close:
            return MatchStatus.MATCHED
        if close and len(probs) > 1 and top + runner_up >= PLAUSIBLE_FLOOR:
            return MatchStatus.AMBIGUOUS
        return MatchStatus.NO_MATCH

    def _decided_by_history(self, ranked: list[MatchCandidate]) -> bool:
        """True if, with the shop's history blanked out, this would not be the same clear match."""
        blank = dict.fromkeys(HISTORY_FEATURES, 0.0)
        shares = _share([self.calibrator.logit({**c.features, **blank}) for c in ranked])
        without = sorted(zip(shares, (c.sku_id for c in ranked), strict=True), key=lambda t: -t[0])
        status = self._status_of([p for p, _ in without])
        return status is not MatchStatus.MATCHED or without[0][1] != ranked[0].sku_id

    def _match_reason(self, ranked: list[MatchCandidate]) -> ReasonCode:
        features = ranked[0].features
        if features["buyer_code"]:
            return ReasonCode.MATCHED_BUYER_CODE
        if features["learned_alias"] or self._decided_by_history(ranked):
            return ReasonCode.MATCHED_FROM_HISTORY
        return ReasonCode.MATCHED_HIGH_CONFIDENCE

    def _decide(self, draft: OrderLineDraft, ranked: list[MatchCandidate]) -> MatchResult:
        status = self._status(ranked)
        confidence = ranked[0].score if ranked else 0.0
        if status is MatchStatus.MATCHED:
            top = ranked[0]
            reasons = [self._match_reason(ranked)]
            entry = self.index.get(top.sku_id)
            if draft.unit is None and entry and _sells_in_several_units(entry.sku):
                status = MatchStatus.UNIT_MISSING
                reasons.append(ReasonCode.UNIT_MISSING)
            return MatchResult(
                status=status,
                sku_id=top.sku_id,
                confidence=confidence,
                candidates=ranked,
                reason_codes=reasons,
            )
        if status is MatchStatus.AMBIGUOUS:
            reason = ReasonCode.AMBIGUOUS_MATCH
        elif confidence >= PLAUSIBLE_FLOOR:
            reason = ReasonCode.LOW_MATCH_CONFIDENCE
        else:
            reason = ReasonCode.NO_MATCH
        return MatchResult(
            status=status, confidence=confidence, candidates=ranked, reason_codes=[reason]
        )
