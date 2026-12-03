"""Calibrator (numpy logistic regression) and choose_threshold (risk control on a dev set)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from tests.matching.support import NO_HISTORY, SHOP, draft
from thokdesk.domain import MatchStatus
from thokdesk.matching import (
    FEATURE_NAMES,
    NEVER_ACCEPT,
    Calibrator,
    CatalogueIndex,
    Matcher,
    choose_threshold,
)


def _logistic_data(n: int, seed: int = 7) -> tuple[list[dict[str, float]], list[int], np.ndarray]:
    """Rows drawn from a known logistic model: P(y=1) = sigmoid(-1 + 3a - 2b)."""
    rng = np.random.default_rng(seed)
    a, b = rng.uniform(0, 1, n), rng.uniform(0, 1, n)
    truth = 1.0 / (1.0 + np.exp(-(-1.0 + 3.0 * a - 2.0 * b)))
    labels = (rng.uniform(0, 1, n) < truth).astype(int)
    rows = [{"a": float(x), "b": float(y)} for x, y in zip(a, b, strict=True)]
    return rows, labels.tolist(), truth


def test_fit_recovers_a_known_logistic_model():
    rows, labels, truth = _logistic_data(4000)
    calibrator = Calibrator(("a", "b"), l2=0.0).fit(rows, labels)
    predicted = np.array([calibrator.predict_proba(r) for r in rows])
    assert np.abs(predicted - truth).mean() < 0.03
    assert calibrator.weights[0] > 0 > calibrator.weights[1]


def test_fit_is_calibrated_in_bins():
    rows, labels, _ = _logistic_data(6000, seed=11)
    calibrator = Calibrator(("a", "b")).fit(rows, labels)
    predicted = np.array([calibrator.predict_proba(r) for r in rows])
    observed = np.array(labels)
    for low in (0.1, 0.3, 0.5, 0.7):
        in_bin = (predicted >= low) & (predicted < low + 0.2)
        assert abs(predicted[in_bin].mean() - observed[in_bin].mean()) < 0.05


def test_l2_keeps_separable_data_finite():
    rows = [{"a": float(x)} for x in np.linspace(0, 1, 50)]
    labels = [int(r["a"] > 0.5) for r in rows]
    calibrator = Calibrator(("a",), l2=0.01).fit(rows, labels)
    assert np.all(np.isfinite(calibrator.weights))
    assert calibrator.predict_proba({"a": 0.9}) > 0.9
    assert calibrator.predict_proba({"a": 0.1}) < 0.1


def test_constant_feature_is_harmless():
    rows = [{"a": float(x), "b": 1.0} for x in np.linspace(0, 1, 40)]
    labels = [int(r["a"] > 0.5) for r in rows]
    calibrator = Calibrator(("a", "b")).fit(rows, labels)
    assert calibrator.weights[1] == pytest.approx(0.0, abs=1e-9)


def test_predict_proba_defaults_missing_features_and_ignores_extras():
    calibrator = Calibrator.hand_set()
    assert calibrator.predict_proba({}) == calibrator.predict_proba({"not_a_feature": 5.0})
    assert 0.0 <= calibrator.predict_proba({}) < 0.01


def test_unfitted_calibrator_is_uninformative():
    assert Calibrator().predict_proba({"coverage": 1.0}) == 0.5


def test_hand_set_prior_orders_evidence_sensibly():
    prior = Calibrator.hand_set()
    exact = dict.fromkeys(("fuzzy", "coverage", "weakest", "phonetic", "alias_exact"), 1.0)
    misspelt = {"fuzzy": 0.6, "coverage": 1.0, "weakest": 1.0, "phonetic": 1.0}
    unrelated = {"fuzzy": 0.45, "coverage": 0.6, "weakest": 0.6}
    assert prior.predict_proba(exact) > 0.98
    assert 0.9 < prior.predict_proba(misspelt) < prior.predict_proba(exact)
    assert prior.predict_proba(unrelated) < 0.1
    assert prior.predict_proba({"buyer_code": 1.0}) > 0.9
    assert prior.predict_proba({**exact, "pack_agree": -1.0}) < prior.predict_proba(exact)


def test_save_and_load_round_trip(tmp_path: Path):
    rows, labels, _ = _logistic_data(500)
    calibrator = Calibrator(("a", "b")).fit(rows, labels)
    calibrator.threshold = 0.83
    path = tmp_path / "calibrator.json"
    calibrator.save(str(path))
    loaded = Calibrator.load(str(path))
    assert loaded.feature_names == ("a", "b")
    assert loaded.threshold == 0.83
    for row in rows[:50]:
        assert loaded.predict_proba(row) == pytest.approx(calibrator.predict_proba(row), abs=1e-12)


def test_hand_set_survives_save_and_load(tmp_path: Path):
    path = tmp_path / "prior.json"
    Calibrator.hand_set().save(str(path))
    loaded = Calibrator.load(str(path))
    assert loaded.feature_names == FEATURE_NAMES
    assert loaded.threshold is None


def test_load_rejects_foreign_or_broken_files(tmp_path: Path):
    foreign = tmp_path / "foreign.json"
    foreign.write_text(json.dumps({"weights": [1.0]}), encoding="utf-8")
    with pytest.raises(ValueError):
        Calibrator.load(str(foreign))
    path = tmp_path / "broken.json"
    Calibrator(("a", "b")).save(str(path))
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["weights"] = [1.0]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        Calibrator.load(str(path))


@pytest.mark.parametrize(
    ("features", "labels"),
    [([], []), ([{"a": 1.0}], [1, 0]), ([{"a": 1.0}], [2])],
)
def test_fit_rejects_bad_input(features: list[dict[str, float]], labels: list[int]):
    with pytest.raises(ValueError):
        Calibrator(("a",)).fit(features, labels)


def test_rejects_negative_l2():
    with pytest.raises(ValueError):
        Calibrator(l2=-1.0)


# ---- choose_threshold -------------------------------------------------------------------------


def test_threshold_all_correct_accepts_everything():
    assert choose_threshold([0.9, 0.4, 0.7], [1, 1, 1]) == 0.4


def test_threshold_lowest_that_meets_the_target():
    probs = [0.95, 0.9, 0.85, 0.8, 0.7, 0.6]
    labels = [1, 1, 1, 1, 0, 0]
    assert choose_threshold(probs, labels, max_error_rate=0.0) == 0.8
    assert choose_threshold(probs, labels, max_error_rate=0.2) == 0.7  # 1 wrong in 5
    assert choose_threshold(probs, labels, max_error_rate=0.5) == 0.6  # 2 wrong in 6


def test_threshold_scan_stops_at_first_failure():
    """Fixed-sequence (Learn-then-Test) order: a wrong top item stops the scan, even though the
    error rate would dip back under the target lower down."""
    probs = [0.99, *np.linspace(0.9, 0.5, 30).tolist()]
    labels = [0, *[1] * 30]
    assert choose_threshold(probs, labels, max_error_rate=0.1) == NEVER_ACCEPT
    assert NEVER_ACCEPT > 1.0


def test_threshold_treats_ties_as_one_step():
    assert choose_threshold([0.9, 0.9, 0.8], [1, 0, 1], max_error_rate=0.4) == NEVER_ACCEPT
    assert choose_threshold([0.9, 0.9, 0.8], [1, 0, 1], max_error_rate=0.5) == 0.8


def test_threshold_controls_error_on_a_synthetic_score_set():
    rng = np.random.default_rng(3)
    probs = rng.uniform(0.0, 1.0, 2000)
    labels = (rng.uniform(0.0, 1.0, 2000) < probs).astype(int)
    threshold = choose_threshold(probs.tolist(), labels.tolist(), max_error_rate=0.05)
    accepted = probs >= threshold
    assert 0.8 < threshold < 1.0
    assert (1 - labels[accepted]).mean() <= 0.05
    assert accepted.sum() > 100  # it still accepts a useful share


@pytest.mark.parametrize(
    ("probs", "labels", "rate"),
    [
        ([], [], 0.02),
        ([0.5], [1, 0], 0.02),
        ([0.5], [3], 0.02),
        ([1.5], [1], 0.02),
        ([0.5], [1], 1.0),
    ],
)
def test_threshold_rejects_bad_input(probs: list[float], labels: list[int], rate: float):
    with pytest.raises(ValueError):
        choose_threshold(probs, labels, max_error_rate=rate)


# ---- fitting on the matcher's own features ---------------------------------------------------

DEV_SET: list[tuple[str, str | None]] = [
    ("tata namak", "TATA-SALT-1KG"),
    ("kolget", "COLGATE-100"),
    ("ashirwad aata", "AASHIRVAAD-5KG"),
    ("surf 1kg", "SURF-EW-1KG"),
    ("surf 500g", "SURF-EW-500"),
    ("parle ji 5 wala", "PARLEG-70"),
    ("parle g 20 wala", "PARLEG-250"),
    ("lays neela", "LAYS-MAGIC-26"),
    ("lays peela", "LAYS-CLASSIC-26"),
    ("kurkure masala", "KURKURE-MASALA-22"),
    ("kurkure hari chutney", "KURKURE-CHUTNEY-22"),
    ("good day butter", "GOODDAY-BUTTER-75"),
    ("bourbon", "BOURBON-150"),
    ("maggi", "MAGGI-70"),
    ("टाटा चाय", "TATA-TEA-250"),
    ("dettol sabun", "DETTOL-SOAP-75"),
    ("Nutella", None),
    ("maggi ketchup", None),
    ("surf excel matic", None),
    ("horlicks", None),
    ("nirma", None),
    ("red bull", None),
]


def test_calibrator_fits_on_matcher_features(index: CatalogueIndex):
    """The eval harness flow: label every candidate the matcher returns, fit, then re-match."""
    prior = Matcher(index)
    rows: list[dict[str, float]] = []
    labels: list[int] = []
    for text, gold in DEV_SET:
        for candidate in prior.match(draft(text), SHOP, NO_HISTORY).candidates:
            rows.append(candidate.features)
            labels.append(int(candidate.sku_id == gold))
    fitted = Matcher(index, calibrator=Calibrator().fit(rows, labels))

    tops = [fitted.match(draft(text), SHOP, NO_HISTORY) for text, _ in DEV_SET]
    correct = [
        int(r.candidates[0].sku_id == gold) if r.candidates else 0
        for r, (_, gold) in zip(tops, DEV_SET, strict=True)
    ]
    threshold = choose_threshold([r.confidence for r in tops], correct, max_error_rate=0.0)
    assert 0.0 <= threshold <= NEVER_ACCEPT
    for result, (_, gold) in zip(tops, DEV_SET, strict=True):
        assert 0.0 <= result.confidence <= 1.0
        if gold is None:
            assert result.status is not MatchStatus.MATCHED
        elif result.status is MatchStatus.MATCHED:
            assert result.sku_id == gold
