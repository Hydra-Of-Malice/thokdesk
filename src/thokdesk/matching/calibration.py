"""Calibrated confidence and a risk-controlled accept threshold.

``Calibrator`` maps one candidate's features to a logit, ``bias + w . standardised(x)``. The
matcher turns the logits of all candidates for one line into shares, with a "none of these"
option at logit 0 (``matcher._share``). ``fit_listwise`` fits exactly that model: a conditional
logit (softmax over the candidates plus "none") by damped Newton steps on the mean cross-entropy
plus an L2 penalty on the learned weights. It is the fit the matcher should use.

Some weights are fixed instead of learned (``FIXED_WEIGHTS``: the two shop-history features). They
keep their hand-set size as a fixed offset in the logit, and the fit learns every other weight
around them. Two reasons. In the synthetic dev set every line whose gold SKU the shop bought before
is a clear match, and no ambiguous or out-of-catalogue line has history, so a learned history
weight reads "bought before means match", which a real shop ordering a new pack would break.
And history is a legitimate domain prior whose size (a tie-breaker, at most +2 logits) is a
product decision, not something to estimate from leaked labels.

The older pointwise ``fit`` (one independent logistic regression per candidate, 0/1 labels) is
kept for backwards compatibility. It runs full-batch gradient descent on the mean log-loss plus an
L2 penalty on the weights (not the bias), with step size 1/L, where L bounds the loss's
curvature. It does not match inference: it labels both twins of an ambiguous line 0, so it learns
that strong text evidence is often wrong and under-scores clean single-candidate matches.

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
from types import MappingProxyType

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

HAND_SET_WEIGHTS: Mapping[str, float] = MappingProxyType(_HAND_SET_WEIGHTS)
"""The hand-set prior's weights, read-only. ``fit_calibration`` shrinks toward them."""

FIXED_WEIGHTS: Mapping[str, float] = MappingProxyType(
    {name: _HAND_SET_WEIGHTS[name] for name in ("history_ordered", "history_share")}
)
"""Weights ``fit_listwise`` keeps at their hand-set size (raw logit units per unit of feature)
instead of learning. See the module docstring for why shop history is fixed."""

_NEWTON_MAX_ITER = 200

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
        self.fixed: tuple[str, ...] = ()  # features whose weight was fixed, not fitted
        self.meta: dict[str, object] = {}  # provenance: how, on what and for which arm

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
        """Pointwise fit on candidate feature dicts and 0/1 labels (1 = the right SKU).

        Kept for backwards compatibility. Prefer ``fit_listwise``, which fits the model the
        matcher actually runs (see the module docstring). Returns ``self``.
        """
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

    def fit_listwise(
        self,
        groups: Sequence[Sequence[Mapping[str, float]]],
        targets: Sequence[Sequence[float]],
        *,
        fixed_weights: Mapping[str, float] | None = None,
        prior_weights: Mapping[str, float] | None = None,
    ) -> Calibrator:
        """Fit the conditional logit the matcher uses at inference. Returns ``self``.

        ``groups[g]`` holds the candidate feature dicts of one line; ``targets[g]`` the target
        probability of each candidate (the rest of the mass, ``1 - sum``, belongs to "none of
        these"). For line g, candidate i gets logit ``z_i = bias + w . standardised(x_i) +
        sum_k fixed_k * x_ik`` and probability ``exp(z_i) / (1 + sum_j exp(z_j))``, exactly as
        ``Matcher`` shares them. The loss is the mean cross-entropy over lines plus
        ``l2 / 2 * |w - w0|^2`` on the learned, standardised weights (not the bias, not the fixed
        ones), where ``w0`` is ``prior_weights`` (raw units, standardised here; default 0, plain
        ridge). With a prior, a weight the data says nothing about stays at the prior instead of
        shrinking to 0. The loss is convex, and damped Newton steps (Armijo backtracking) reach
        the optimum in a few dozen iterations.

        ``fixed_weights`` defaults to ``FIXED_WEIGHTS``; pass ``{}`` to learn every weight. A
        fixed feature keeps mean 0 and scale 1, so its saved weight is the raw fixed weight.
        """
        fixed = dict(FIXED_WEIGHTS if fixed_weights is None else fixed_weights)
        unknown = set(fixed) - set(self.feature_names)
        if unknown:
            raise ValueError(f"fixed weights for unknown features: {sorted(unknown)}")
        if len(groups) != len(targets) or not groups:
            raise ValueError("need the same, non-zero number of candidate groups and targets")
        rows: list[Mapping[str, float]] = []
        mass: list[float] = []
        sizes: list[int] = []
        for group, target in zip(groups, targets, strict=True):
            if len(group) != len(target):
                raise ValueError("each target needs one value per candidate")
            t = np.asarray(target, dtype=np.float64)
            if np.any(t < 0.0) or t.sum() > 1.0 + 1e-9:
                raise ValueError("targets must be >= 0 and sum to at most 1 per group")
            if group:  # a line without candidates is "none" with certainty: no information
                rows.extend(group)
                mass.extend(t.tolist())
                sizes.append(len(group))
        if not rows:
            raise ValueError("no candidates to fit on")
        x = self._matrix(rows)
        t = np.asarray(mass)
        names = np.array(self.feature_names)
        learn = np.array([name not in fixed for name in names])
        fixed_w = np.array([fixed[name] for name in names[~learn]])
        offset = x[:, ~learn] @ fixed_w
        mean = x[:, learn].mean(axis=0)
        std = x[:, learn].std(axis=0)
        scale = np.where(std > 0.0, std, 1.0)
        design = np.hstack([(x[:, learn] - mean) / scale, np.ones((len(t), 1))])
        starts = np.concatenate([[0], np.cumsum(sizes)[:-1]])
        group_of = np.repeat(np.arange(len(sizes)), sizes)
        n = float(len(sizes))
        penalty = np.full(design.shape[1], self.l2)
        penalty[-1] = 0.0
        prior = prior_weights or {}
        prior_w = np.array([float(prior.get(name, 0.0)) for name in names[learn]])
        centre = np.append(prior_w * scale, 0.0)  # in standardised units; the bias is free

        def evaluate(theta: FloatArray) -> tuple[float, FloatArray, FloatArray]:
            z = design @ theta + offset
            top = np.maximum(np.maximum.reduceat(z, starts), 0.0)
            e = np.exp(z - top[group_of])
            denom = np.exp(-top) + np.add.reduceat(e, starts)
            log_norm = top + np.log(denom)  # log(1 + sum_j exp(z_j)) per line
            p = e / denom[group_of]
            loss = (log_norm.sum() - t @ z) / n + 0.5 * float(penalty @ (theta - centre) ** 2)
            return loss, p, z

        theta = centre.copy()
        loss, p, _ = evaluate(theta)
        for _ in range(_NEWTON_MAX_ITER):
            gradient = design.T @ (p - t) / n + penalty * (theta - centre)
            if float(np.linalg.norm(gradient)) < self.tol:
                break
            weighted = design * p[:, None]
            per_line = np.add.reduceat(weighted, starts)
            hessian = (weighted.T @ design - per_line.T @ per_line) / n + np.diag(penalty)
            hessian += 1e-10 * np.eye(len(theta))  # constant columns and an unpenalised bias
            direction = -np.linalg.solve(hessian, gradient)
            slope = float(gradient @ direction)
            step = 1.0
            while step > 1e-12:
                candidate = theta + step * direction
                new_loss, new_p, _ = evaluate(candidate)
                if new_loss <= loss + 1e-4 * step * slope:
                    break
                step *= 0.5
            else:
                break  # no descent left at machine precision
            theta, loss, p = candidate, new_loss, new_p

        self.weights = np.zeros(len(self.feature_names))
        self.weights[learn] = theta[:-1]
        self.weights[~learn] = fixed_w
        self.mean = np.zeros(len(self.feature_names))
        self.mean[learn] = mean
        self.scale = np.ones(len(self.feature_names))
        self.scale[learn] = scale
        self.bias = float(theta[-1])
        self.fixed = tuple(str(name) for name in names[~learn])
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

    def save(self, path: str | Path) -> None:
        """Write the calibrator as JSON (weights, standardisation, threshold, feature order,
        which weights were fixed, and ``meta``). Creates the parent directory."""
        payload = {
            "format": _FORMAT,
            "feature_names": list(self.feature_names),
            "weights": self.weights.tolist(),
            "bias": self.bias,
            "mean": self.mean.tolist(),
            "scale": self.scale.tolist(),
            "l2": self.l2,
            "threshold": self.threshold,
            "fixed_features": list(self.fixed),
            "meta": self.meta,
        }
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
        target.write_text(text, encoding="utf-8", newline="\n")

    @classmethod
    def load(cls, path: str | Path) -> Calibrator:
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
        threshold = payload.get("threshold")
        calibrator.threshold = None if threshold is None else float(threshold)
        calibrator.fixed = tuple(payload.get("fixed_features", ()))
        calibrator.meta = dict(payload.get("meta", {}))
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
