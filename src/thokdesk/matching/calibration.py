"""Calibrated confidence and a risk-controlled accept threshold.

``Calibrator`` is a numpy-only logistic regression, P(candidate is the right SKU | features).
Fitting standardises each feature, then runs full-batch gradient descent on the mean log-loss plus
an L2 penalty on the weights (not the bias), with step size 1/L, where L bounds the loss's
curvature. That step guarantees the loss never goes up. The penalty keeps the weights finite even
when the dev set is perfectly separable, which it often is with a few hundred lines.

Before a calibrator has been fitted, ``Calibrator.hand_set`` gives a documented prior with weights
chosen by hand (see ``_HAND_SET_WEIGHTS``). It is a reasonable starting point, but it is not
calibrated. Fit on a labelled dev set before you quote its numbers.

``choose_threshold`` picks the accept threshold on a dev set. It walks the thresholds from the
strictest down and stops at the first one whose error rate among accepted items exceeds the
target. This is the fixed-sequence order of Learn-then-Test (Angelopoulos et al., 2021,
arXiv:2110.01052), the risk-control framework behind MAPIE's selective-classification tools. Every
threshold above the chosen one also met the target, so one lucky dip in the curve cannot make it
accept more. The test here is the empirical error rate. Full LTT replaces it with a binomial-tail
p-value at level delta, which turns "error <= target on dev" into "error <= target on new data with
probability >= 1 - delta". See README.md.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from thokdesk.matching.features import FEATURE_NAMES

FloatArray = NDArray[np.float64]

_FORMAT = "thokdesk.matching.calibrator/v1"

# Hand-set prior, in logit units per unit of feature. The relative sizes encode:
# * identifiers (the shop's buyer code, its learned phrase) outweigh any text evidence;
# * explaining *every* word the buyer wrote (coverage, weakest) matters more than raw fuzzy overlap,
#   so "maggi ketchup" does not ride on "maggi";
# * a written pack size, price point or flavour is strong enough to split near-twins;
# * history is a tie-breaker (+2 at most), not a verdict;
# * a word the buyer left out of every name of a SKU (``unsaid``, 4 per unit) costs more than
#   history can give back, so "tata namak" goes to Tata Salt, not to a shop's usual Tata Salt Lite.
#   An unsaid word is usually 0.6-0.8 unexplained (2.4-3.2 logits), below a written pack size's 4.
# With every text feature at 1 and an exact alias, the logit is +4.4 (p = 0.99); a misspelling that
# only the sound keys catch ("kolget") lands near +3 (p = 0.95); unrelated text stays below -1.5.
_HAND_SET_WEIGHTS: dict[str, float] = {
    "fuzzy": 1.0,
    "coverage": 5.0,
    "weakest": 6.0,
    "phonetic": 1.0,
    "alias_exact": 1.0,
    "learned_alias": 12.0,
    "buyer_code": 12.0,
    "dense": 2.0,
    "rerank": 2.0,
    "history_ordered": 1.0,
    "history_share": 1.0,
    "pack_agree": 2.0,
    "price_agree": 1.5,
    "variant_agree": 1.5,
    "unsaid": 4.0,
}
_HAND_SET_BIAS = -9.6

NEVER_ACCEPT = math.nextafter(1.0, 2.0)
"""Threshold above every probability: returned when no threshold meets the error target."""


def _sigmoid(z: FloatArray) -> FloatArray:
    return 0.5 * (1.0 + np.tanh(0.5 * z))


class Calibrator:
    """Logistic regression from match features to the probability that a candidate is right."""

    def __init__(
        self,
        feature_names: Sequence[str] = FEATURE_NAMES,
        *,
        l2: float = 0.01,
        max_iter: int = 20_000,
        tol: float = 1e-7,
    ) -> None:
        """An unfitted calibrator (all weights zero, so every probability is 0.5).

        ``l2`` is the penalty on standardised weights; ``max_iter``/``tol`` bound gradient descent.
        """
        if l2 < 0:
            raise ValueError("l2 must be >= 0")
        self.feature_names: tuple[str, ...] = tuple(feature_names)
        self.l2 = l2
        self.max_iter = max_iter
        self.tol = tol
        size = len(self.feature_names)
        self.weights: FloatArray = np.zeros(size)
        self.bias = 0.0
        self.mean: FloatArray = np.zeros(size)
        self.scale: FloatArray = np.ones(size)
        self.threshold: float | None = None  # accept threshold chosen on dev data, if any

    @classmethod
    def hand_set(cls) -> Calibrator:
        """The documented hand-set prior (``_HAND_SET_WEIGHTS``), used until one is fitted.

        It works with or without dense/rerank scores: those features read 0 when absent.
        """
        calibrator = cls()
        calibrator.weights = np.array([_HAND_SET_WEIGHTS[n] for n in calibrator.feature_names])
        calibrator.bias = _HAND_SET_BIAS
        return calibrator

    def _matrix(self, rows: Sequence[Mapping[str, float]]) -> FloatArray:
        return np.array(
            [[float(row.get(name, 0.0)) for name in self.feature_names] for row in rows],
            dtype=np.float64,
        ).reshape(len(rows), len(self.feature_names))

    def fit(self, features: list[dict[str, float]], labels: list[int]) -> Calibrator:
        """Fit on candidate feature dicts and 0/1 labels (1 = the right SKU). Returns ``self``."""
        if len(features) != len(labels) or not features:
            raise ValueError("need the same, non-zero number of feature rows and labels")
        y = np.asarray(labels, dtype=np.float64)
        if not np.all((y == 0.0) | (y == 1.0)):
            raise ValueError("labels must be 0 or 1")
        x = self._matrix(features)
        self.mean = x.mean(axis=0)
        std = x.std(axis=0)
        self.scale = np.where(std > 0.0, std, 1.0)
        design = np.hstack([(x - self.mean) / self.scale, np.ones((len(y), 1))])
        # Log-loss curvature is at most 0.25 * X^T X / n; add the penalty for the Lipschitz bound.
        curvature = 0.25 * float(np.linalg.eigvalsh(design.T @ design / len(y)).max()) + self.l2
        step = 1.0 / curvature
        penalised = np.ones(design.shape[1])
        penalised[-1] = 0.0
        theta = np.zeros(design.shape[1])
        for _ in range(self.max_iter):
            residual = _sigmoid(design @ theta) - y
            gradient = design.T @ residual / len(y) + self.l2 * penalised * theta
            theta -= step * gradient
            if float(np.linalg.norm(gradient)) < self.tol:
                break
        self.weights = theta[:-1].copy()
        self.bias = float(theta[-1])
        return self

    def logit(self, features: Mapping[str, float]) -> float:
        """The linear score before the sigmoid (log-odds that the candidate is right)."""
        x = self._matrix([features])[0]
        return float(self.bias + ((x - self.mean) / self.scale) @ self.weights)

    def predict_proba(self, features: dict[str, float]) -> float:
        """Probability in [0, 1] that the candidate with these features is the right SKU.

        Missing features count as 0; unknown keys are ignored.
        """
        return float(_sigmoid(np.array(self.logit(features))))

    def save(self, path: str) -> None:
        """Write the calibrator as JSON (weights, standardisation, threshold, feature order)."""
        payload = {
            "format": _FORMAT,
            "feature_names": list(self.feature_names),
            "weights": self.weights.tolist(),
            "bias": self.bias,
            "mean": self.mean.tolist(),
            "scale": self.scale.tolist(),
            "l2": self.l2,
            "threshold": self.threshold,
        }
        Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str) -> Calibrator:
        """Read a calibrator written by ``save``. Raises ``ValueError`` on a foreign file."""
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if payload.get("format") != _FORMAT:
            raise ValueError(f"{path} is not a {_FORMAT} file")
        names = payload["feature_names"]
        if (
            not len(names)
            == len(payload["weights"])
            == len(payload["mean"])
            == len(payload["scale"])
        ):
            raise ValueError(f"{path}: weight vectors do not match the feature names")
        calibrator = cls(names, l2=payload["l2"])
        calibrator.weights = np.asarray(payload["weights"], dtype=np.float64)
        calibrator.bias = float(payload["bias"])
        calibrator.mean = np.asarray(payload["mean"], dtype=np.float64)
        calibrator.scale = np.asarray(payload["scale"], dtype=np.float64)
        calibrator.threshold = payload.get("threshold")
        return calibrator


def choose_threshold(
    probs: list[float], labels: list[int], *, max_error_rate: float = 0.02
) -> float:
    """Lowest accept threshold whose error rate among accepted dev items stays <= the target.

    ``probs`` are the top candidate's probabilities on a dev set; ``labels`` are 1 where that top
    candidate was right (0 for wrong SKUs and for out-of-catalogue lines). An item is accepted when
    its probability is >= the threshold. Thresholds are tried from the strictest down and the scan
    stops at the first failure (Learn-then-Test fixed-sequence order), so every stricter threshold
    also met the target. Returns ``NEVER_ACCEPT`` (just above 1.0) if even the strictest fails.
    """
    if len(probs) != len(labels) or not probs:
        raise ValueError("need the same, non-zero number of probabilities and labels")
    if not 0.0 <= max_error_rate < 1.0:
        raise ValueError("max_error_rate must be in [0, 1)")
    p = np.asarray(probs, dtype=np.float64)
    y = np.asarray(labels, dtype=np.float64)
    if not np.all((y == 0.0) | (y == 1.0)):
        raise ValueError("labels must be 0 or 1")
    if np.any((p < 0.0) | (p > 1.0)):
        raise ValueError("probabilities must be in [0, 1]")

    order = np.argsort(-p, kind="stable")
    p, y = p[order], y[order]
    errors = np.cumsum(1.0 - y)
    accepted = np.arange(1, len(p) + 1)
    # Accepting "p >= t" takes every tie, so only the last index of each tie group is a threshold.
    group_ends = np.flatnonzero(np.append(p[1:] != p[:-1], True))
    chosen = NEVER_ACCEPT
    for end in group_ends:
        if errors[end] / accepted[end] > max_error_rate:
            break
        chosen = float(p[end])
    return chosen
