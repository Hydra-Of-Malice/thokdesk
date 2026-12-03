"""One calibration procedure for production and the eval: ``fit_calibration``.

``scripts/fit_calibrator.py`` runs it on the dev matching split and saves the result to
``data/calibration/<arm>.json``; the app loads that file (``load_calibrator``), and the eval either
scores the same file or, without one, runs this same function on the dev split before test.

Steps:

1. Match every case once with the given matcher. Candidate retrieval and features do not depend
   on the calibrator, so these candidates serve every later step.
2. Turn each case's gold label into a target distribution over its candidates plus "none of
   these" (``listwise_targets``) and fit ``Calibrator.fit_listwise``, the conditional logit the
   matcher runs at inference. The shop-history weights stay fixed (``FIXED_WEIGHTS``).
3. Install the fitted calibrator and decide every case again (``Matcher.rescore``), with the
   matcher's own sharing, ambiguity margin and identifier checks, and with the accept threshold
   at 0. A case that is still not MATCHED / UNIT_MISSING can never be accepted (the runner-up is
   too close, or the shop's own code names another SKU), so it carries no accept risk. The rest go
   to ``choose_threshold`` with their real output confidence and whether the accepted SKU was the
   gold one. The threshold is never below ``min_threshold``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from thokdesk.domain.customers import Customer, CustomerHistory
from thokdesk.domain.enums import MatchStatus
from thokdesk.domain.orders import MatchResult, OrderLineDraft
from thokdesk.matching.calibration import (
    FIXED_WEIGHTS,
    HAND_SET_WEIGHTS,
    NEVER_ACCEPT,
    Calibrator,
    choose_threshold,
)
from thokdesk.matching.matcher import PLAUSIBLE_FLOOR, Matcher

logger = logging.getLogger(__name__)

ACCEPTED = (MatchStatus.MATCHED, MatchStatus.UNIT_MISSING)

DEFAULT_MAX_ERROR_RATE = 0.0
"""Target wrong-SKU rate among accepted dev lines for ``choose_threshold``: none. With a few
hundred dev lines and about 150 accepts, a 1% target lets the highest-scored dev error through, and
on the dev split that error ("maggi 12 wala", where "12 wala box" may mean a pack of 12) becomes a
false order. So the threshold sits above every dev error. Zero dev errors in n accepts still
allows a true rate up to about 3/n (rule of three); quote it that way."""

DEFAULT_L2 = 0.1
"""Prior strength (L2 on standardised weights, toward the hand-set prior). Five-fold
cross-validated listwise log-loss on the dev split is flat from 0.01 to 1 (0.331 to 0.337, standard
error about 0.04), so the data cannot pin the weights tightly; 0.1 lets the fit move the weights the
dev set clearly asks for (coverage, price, unsaid, bias) and keeps the rest near the prior."""


@dataclass(frozen=True)
class CalibrationCase:
    """One labelled product mention for fitting: what the matcher sees, and the gold answer."""

    draft: OrderLineDraft
    customer: Customer
    history: CustomerHistory
    expected_status: MatchStatus
    expected_sku_id: str | None = None
    acceptable_sku_ids: tuple[str, ...] = field(default_factory=tuple)


def listwise_targets(case: CalibrationCase, candidate_ids: Sequence[str]) -> list[float]:
    """Target probability per candidate; whatever is left (``1 - sum``) is "none of these".

    MATCHED / UNIT_MISSING: all mass on the gold SKU if it was retrieved, else on "none".
    AMBIGUOUS: spread evenly over the acceptable SKUs that were retrieved, else "none".
    NO_MATCH: "none".
    """
    if case.expected_status in ACCEPTED and case.expected_sku_id:
        gold = {case.expected_sku_id}
    elif case.expected_status is MatchStatus.AMBIGUOUS:
        gold = set(case.acceptable_sku_ids)
    else:
        gold = set()
    hits = [sku_id in gold for sku_id in candidate_ids]
    share = 1.0 / sum(hits) if any(hits) else 0.0
    return [share if hit else 0.0 for hit in hits]


def _accept_label(case: CalibrationCase, result: MatchResult) -> int:
    return int(case.expected_status in ACCEPTED and result.sku_id == case.expected_sku_id)


def fit_calibration(
    matcher: Matcher,
    cases: Sequence[CalibrationCase],
    *,
    max_error_rate: float = DEFAULT_MAX_ERROR_RATE,
    min_threshold: float = PLAUSIBLE_FLOOR,
    l2: float = DEFAULT_L2,
    prior_weights: Mapping[str, float] = HAND_SET_WEIGHTS,
    fixed_weights: Mapping[str, float] = FIXED_WEIGHTS,
    results: Sequence[MatchResult] | None = None,
) -> Calibrator:
    """Fit a listwise calibrator and its accept threshold on labelled ``cases`` (dev only).

    ``matcher`` supplies the index, reranker and ambiguity margin; its own calibrator and threshold
    do not matter. The weights are shrunk toward ``prior_weights`` (the hand-set prior; pass ``{}``
    to shrink toward 0) with strength ``l2``, and ``fixed_weights`` are not learned at all (see
    ``Calibrator.fit_listwise``). Pass ``results`` (``matcher.match`` on each case, same order)
    to skip the matching pass, e.g. when they were already computed with live providers.

    The returned calibrator carries ``threshold`` (at least ``min_threshold``, or
    ``NEVER_ACCEPT``) and ``meta`` with the settings, the case count and the dev accept counts at
    that threshold. Raises ``ValueError`` if no case has the right SKU among its candidates.
    """
    if not cases:
        raise ValueError("need at least one calibration case")
    if results is None:
        results = [matcher.match(c.draft, c.customer, c.history) for c in cases]
    if len(results) != len(cases):
        raise ValueError("need one match result per case")
    groups = [[c.features for c in r.candidates] for r in results]
    targets = [
        listwise_targets(case, [c.sku_id for c in r.candidates])
        for case, r in zip(cases, results, strict=True)
    ]
    if not any(sum(t) > 0.0 for t in targets):
        raise ValueError("no case has its right SKU among the candidates; cannot fit")
    calibrator = Calibrator(l2=l2).fit_listwise(
        groups, targets, fixed_weights=fixed_weights, prior_weights=prior_weights
    )

    probe = Matcher(
        matcher.index,
        reranker=matcher.reranker,
        calibrator=calibrator,
        accept_threshold=0.0,
        ambiguity_margin=matcher.ambiguity_margin,
    )
    rescored = [probe.rescore(case.draft, r) for case, r in zip(cases, results, strict=True)]
    acceptable = [
        (r.confidence, _accept_label(case, r))
        for case, r in zip(cases, rescored, strict=True)
        if r.status in ACCEPTED
    ]
    threshold = NEVER_ACCEPT
    if acceptable:
        threshold = choose_threshold(
            [p for p, _ in acceptable], [y for _, y in acceptable], max_error_rate=max_error_rate
        )
    calibrator.threshold = max(threshold, min_threshold)
    accepted = [y for p, y in acceptable if p >= calibrator.threshold]
    calibrator.meta = {
        "method": "listwise conditional logit (softmax over candidates + none)",
        "prior": "hand-set" if dict(prior_weights) == dict(HAND_SET_WEIGHTS) else "custom",
        "l2": l2,
        "fixed_features": list(calibrator.fixed),
        "cases": len(cases),
        "max_error_rate": max_error_rate,
        "min_threshold": min_threshold,
        "ambiguity_margin": matcher.ambiguity_margin,
        "accepted": len(accepted),
        "wrong_accepted": len(accepted) - sum(accepted),
    }
    return calibrator


def calibrator_path(directory: str | Path, arm: str) -> Path:
    """Where the fitted calibrator for ``arm`` lives: ``<directory>/<arm>.json``."""
    return Path(directory) / f"{arm}.json"


def load_calibrator(directory: str | Path, arm: str) -> Calibrator | None:
    """The saved calibrator for ``arm``, or ``None`` (with a logged warning) if there is none.

    A file that exists but cannot be read is an error: a broken artifact should not silently fall
    back to the hand-set prior.
    """
    path = calibrator_path(directory, arm)
    if not path.is_file():
        logger.warning(
            "no fitted calibrator at %s: matching uses the hand-set prior and the configured "
            "accept threshold (run scripts/fit_calibrator.py --arm %s)",
            path,
            arm,
        )
        return None
    calibrator = Calibrator.load(path)
    saved_arm = calibrator.meta.get("arm")
    if saved_arm is not None and saved_arm != arm:
        logger.warning("%s was fitted for arm %r, loaded for arm %r", path, saved_arm, arm)
    return calibrator
