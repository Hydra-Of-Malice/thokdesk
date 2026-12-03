"""Listwise calibration (``Calibrator.fit_listwise``) and the shared ``fit_calibration`` flow."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pytest

from tests.matching.support import NO_HISTORY, SHOP, draft, history_of
from thokdesk.domain import MatchStatus
from thokdesk.matching import (
    FIXED_WEIGHTS,
    HAND_SET_WEIGHTS,
    NEVER_ACCEPT,
    PLAUSIBLE_FLOOR,
    CalibrationCase,
    Calibrator,
    CatalogueIndex,
    Matcher,
    calibrator_path,
    fit_calibration,
    listwise_targets,
    load_calibrator,
)
from thokdesk.matching.matcher import _share

# ---- the conditional-logit fit -----------------------------------------------------------------


def _softmax_with_none(z: np.ndarray) -> np.ndarray:
    e = np.exp(z)
    return e / (1.0 + e.sum())


def _choice_data(
    n: int, seed: int = 5
) -> tuple[list[list[dict[str, float]]], list[list[float]], list[list[float]]]:
    """Lines of 1-4 candidates drawn from a known model: z = -2 + 4a - 3b, "none" at 0.

    Returns the groups, one-hot sampled targets, and the true probabilities.
    """
    rng = np.random.default_rng(seed)
    groups, targets, truth = [], [], []
    for _ in range(n):
        k = int(rng.integers(1, 5))
        a, b = rng.uniform(0, 1, k), rng.uniform(0, 1, k)
        p = _softmax_with_none(-2.0 + 4.0 * a - 3.0 * b)
        pick = rng.choice(k + 1, p=[*p, 1.0 - p.sum()])
        groups.append([{"a": float(x), "b": float(y)} for x, y in zip(a, b, strict=True)])
        targets.append([float(i == pick) for i in range(k)])
        truth.append(p.tolist())
    return groups, targets, truth


def _shares(calibrator: Calibrator, group: list[dict[str, float]]) -> list[float]:
    return _share([calibrator.logit(row) for row in group])


def test_listwise_fit_recovers_a_known_conditional_logit():
    groups, targets, truth = _choice_data(6000)
    calibrator = Calibrator(("a", "b"), l2=0.0).fit_listwise(groups, targets, fixed_weights={})
    raw = calibrator.weights / calibrator.scale
    bias = calibrator.bias - float(raw @ calibrator.mean)
    assert raw == pytest.approx([4.0, -3.0], abs=0.35)
    assert bias == pytest.approx(-2.0, abs=0.35)
    errors = [
        abs(p - q)
        for group, true in zip(groups[:300], truth[:300], strict=True)
        for p, q in zip(_shares(calibrator, group), true, strict=True)
    ]
    assert float(np.mean(errors)) < 0.03


def test_listwise_fit_matches_inference_where_pointwise_does_not():
    """Twins labelled "either" (0.5 / 0.5) and clean lone candidates with the same text evidence.

    A pointwise fit labels both twins 0 and learns that strong text is often wrong; the listwise
    fit lets the twins share the mass, so a lone strong candidate stays confident.
    """
    strong, weak = {"text": 1.0}, {"text": 0.2}
    twins = ([strong, strong, weak], [0.5, 0.5, 0.0])
    lone = ([strong, weak], [1.0, 0.0])
    junk = ([weak, weak], [0.0, 0.0])
    groups, targets = zip(*([twins] * 40 + [lone] * 40 + [junk] * 20), strict=True)

    listwise = Calibrator(("text",), l2=0.0).fit_listwise(groups, targets, fixed_weights={})
    rows = [row for group in groups for row in group]
    labels = [int(t == 1.0) for target in targets for t in target]
    pointwise = Calibrator(("text",)).fit(rows, labels)

    lone_share = _shares(listwise, lone[0])[0]
    assert lone_share > 0.95
    assert _shares(listwise, twins[0])[:2] == pytest.approx([0.5, 0.5], abs=0.02)
    assert _shares(pointwise, lone[0])[0] < lone_share - 0.2


def test_fixed_weights_are_kept_and_the_rest_fit_around_them():
    groups, targets, _ = _choice_data(1500)
    for group in groups:
        for row in group:
            row["history_ordered"] = 1.0  # every row: would otherwise be absorbed in the bias
    names = ("a", "b", "history_ordered")
    calibrator = Calibrator(names).fit_listwise(
        groups, targets, fixed_weights={"history_ordered": 1.0}
    )
    assert calibrator.fixed == ("history_ordered",)
    assert calibrator.weights[2] == 1.0
    assert (calibrator.mean[2], calibrator.scale[2]) == (0.0, 1.0)
    raw = calibrator.weights[:2] / calibrator.scale[:2]
    bias = calibrator.bias - float(raw @ calibrator.mean[:2])
    assert bias + 1.0 == pytest.approx(-2.0, abs=0.4)  # the fixed +1 is not double counted


def test_default_fixed_weights_are_the_hand_set_history_weights():
    assert dict(FIXED_WEIGHTS) == {
        "history_ordered": HAND_SET_WEIGHTS["history_ordered"],
        "history_share": HAND_SET_WEIGHTS["history_share"],
    }
    groups, targets, _ = _choice_data(200)
    calibrator = Calibrator().fit_listwise(groups, targets)
    fixed = {n: w for n, w in zip(calibrator.feature_names, calibrator.weights, strict=True)}
    assert calibrator.fixed == ("history_ordered", "history_share")
    assert fixed["history_ordered"] == fixed["history_share"] == 1.0


def test_prior_holds_weights_the_data_says_nothing_about():
    groups, targets, _ = _choice_data(800)
    names = ("a", "b", "code")  # "code" is always 0: no information
    plain = Calibrator(names).fit_listwise(groups, targets, fixed_weights={})
    prior = Calibrator(names).fit_listwise(
        groups, targets, fixed_weights={}, prior_weights={"code": 12.0}
    )
    assert plain.weights[2] == pytest.approx(0.0, abs=1e-6)
    assert prior.weights[2] / prior.scale[2] == pytest.approx(12.0, abs=1e-6)


def test_listwise_fit_skips_lines_without_candidates_and_survives_save(tmp_path: Path):
    groups, targets, _ = _choice_data(300)
    calibrator = Calibrator(("a", "b")).fit_listwise(
        [*groups, []], [*targets, []], fixed_weights={}
    )
    calibrator.threshold, calibrator.meta = 0.91, {"split": "dev", "cases": 301}
    path = tmp_path / "nested" / "cal.json"
    calibrator.save(path)
    loaded = Calibrator.load(path)
    assert (loaded.threshold, loaded.meta, loaded.fixed) == (0.91, calibrator.meta, ())
    for group in groups[:20]:
        assert _shares(loaded, group) == pytest.approx(_shares(calibrator, group), abs=1e-12)


@pytest.mark.parametrize(
    ("groups", "targets"),
    [
        ([], []),
        ([[{"a": 1.0}]], []),
        ([[{"a": 1.0}]], [[0.5, 0.5]]),
        ([[{"a": 1.0}]], [[1.5]]),
        ([[{"a": 1.0}]], [[-0.1]]),
        ([[]], [[]]),
    ],
)
def test_listwise_fit_rejects_bad_input(groups: list, targets: list):
    with pytest.raises(ValueError):
        Calibrator(("a",)).fit_listwise(groups, targets, fixed_weights={})


def test_listwise_fit_rejects_fixed_weights_for_unknown_features():
    with pytest.raises(ValueError):
        Calibrator(("a",)).fit_listwise([[{"a": 1.0}]], [[1.0]], fixed_weights={"zzz": 1.0})


# ---- targets -----------------------------------------------------------------------------------


def _case(status: MatchStatus, sku: str | None = None, acceptable: tuple[str, ...] = ()):
    return CalibrationCase(draft("x"), SHOP, NO_HISTORY, status, sku, acceptable)


def test_listwise_targets_per_status():
    ids = ["A", "B", "C"]
    assert listwise_targets(_case(MatchStatus.MATCHED, "B"), ids) == [0.0, 1.0, 0.0]
    assert listwise_targets(_case(MatchStatus.UNIT_MISSING, "C"), ids) == [0.0, 0.0, 1.0]
    assert listwise_targets(_case(MatchStatus.MATCHED, "Z"), ids) == [0.0, 0.0, 0.0]
    ambiguous = _case(MatchStatus.AMBIGUOUS, acceptable=("A", "C", "Z"))
    assert listwise_targets(ambiguous, ids) == [0.5, 0.0, 0.5]
    assert listwise_targets(_case(MatchStatus.AMBIGUOUS, acceptable=("Z",)), ids) == [0.0] * 3
    assert listwise_targets(_case(MatchStatus.NO_MATCH), ids) == [0.0] * 3


# ---- fit_calibration on the matcher's own candidates --------------------------------------------

DEV: list[tuple[str, MatchStatus, str | None, tuple[str, ...]]] = [
    ("tata namak", MatchStatus.MATCHED, "TATA-SALT-1KG", ()),
    ("kolget", MatchStatus.MATCHED, "COLGATE-100", ()),
    ("ashirwad aata", MatchStatus.MATCHED, "AASHIRVAAD-5KG", ()),
    ("surf 1kg", MatchStatus.MATCHED, "SURF-EW-1KG", ()),
    ("surf 500g", MatchStatus.MATCHED, "SURF-EW-500", ()),
    ("parle ji 5 wala", MatchStatus.MATCHED, "PARLEG-70", ()),
    ("parle g 20 wala", MatchStatus.MATCHED, "PARLEG-250", ()),
    ("lays neela", MatchStatus.MATCHED, "LAYS-MAGIC-26", ()),
    ("lays peela", MatchStatus.MATCHED, "LAYS-CLASSIC-26", ()),
    ("kurkure masala", MatchStatus.MATCHED, "KURKURE-MASALA-22", ()),
    ("good day butter", MatchStatus.MATCHED, "GOODDAY-BUTTER-75", ()),
    ("bourbon", MatchStatus.MATCHED, "BOURBON-150", ()),
    ("टाटा चाय", MatchStatus.MATCHED, "TATA-TEA-250", ()),
    ("surf", MatchStatus.AMBIGUOUS, None, ("SURF-EW-500", "SURF-EW-1KG")),
    ("lays", MatchStatus.AMBIGUOUS, None, ("LAYS-MAGIC-26", "LAYS-CLASSIC-26")),
    ("Nutella", MatchStatus.NO_MATCH, None, ()),
    ("maggi ketchup", MatchStatus.NO_MATCH, None, ()),
    ("horlicks", MatchStatus.NO_MATCH, None, ()),
    ("red bull", MatchStatus.NO_MATCH, None, ()),
]


def _dev_cases() -> list[CalibrationCase]:
    return [
        CalibrationCase(draft(text), SHOP, NO_HISTORY, status, sku, acceptable)
        for text, status, sku, acceptable in DEV
    ]


def test_fit_calibration_threshold_is_risk_controlled_on_real_output(index: CatalogueIndex):
    cases = _dev_cases()
    calibrator = fit_calibration(Matcher(index), cases)
    assert calibrator.threshold is not None
    assert PLAUSIBLE_FLOOR <= calibrator.threshold <= NEVER_ACCEPT
    assert calibrator.meta["cases"] == len(cases)
    assert calibrator.meta["wrong_accepted"] == 0
    fitted = Matcher(index, calibrator=calibrator, accept_threshold=calibrator.threshold)
    accepted = 0
    for case in cases:
        result = fitted.match(case.draft, case.customer, case.history)
        if result.status in (MatchStatus.MATCHED, MatchStatus.UNIT_MISSING):
            accepted += 1
            assert result.sku_id == case.expected_sku_id
        if case.expected_status is MatchStatus.AMBIGUOUS:
            assert result.status is not MatchStatus.MATCHED
    assert accepted == calibrator.meta["accepted"] > 0


def test_fit_calibration_with_precomputed_results_is_identical(index: CatalogueIndex):
    cases = _dev_cases()
    matcher = Matcher(index)
    results = [matcher.match(c.draft, c.customer, c.history) for c in cases]
    a = fit_calibration(matcher, cases)
    b = fit_calibration(matcher, cases, results=results)
    assert a.threshold == b.threshold
    assert np.array_equal(a.weights, b.weights)


def test_fit_calibration_needs_a_retrievable_right_answer(index: CatalogueIndex):
    with pytest.raises(ValueError):
        fit_calibration(Matcher(index), [])
    nothing = [CalibrationCase(draft("Nutella"), SHOP, NO_HISTORY, MatchStatus.NO_MATCH)]
    with pytest.raises(ValueError):
        fit_calibration(Matcher(index), nothing)


def test_fitted_calibrator_keeps_identifiers_strong(index: CatalogueIndex):
    """A dev set without buyer codes says nothing about their weight: the prior keeps it at the
    hand-set size instead of letting the penalty shrink it to 0."""
    calibrator = fit_calibration(Matcher(index), _dev_cases())
    weights = dict(
        zip(calibrator.feature_names, calibrator.weights / calibrator.scale, strict=True)
    )
    assert weights["buyer_code"] == pytest.approx(HAND_SET_WEIGHTS["buyer_code"])
    assert weights["learned_alias"] == pytest.approx(HAND_SET_WEIGHTS["learned_alias"])
    shrunk = fit_calibration(Matcher(index), _dev_cases(), prior_weights={})
    assert shrunk.weights[shrunk.feature_names.index("buyer_code")] == pytest.approx(0.0)


def test_history_does_not_decide_a_clean_single_match(index: CatalogueIndex):
    """The same clean text scores (almost) the same for a shop that never bought the SKU."""
    calibrator = fit_calibration(Matcher(index), _dev_cases())
    fitted = Matcher(index, calibrator=calibrator, accept_threshold=calibrator.threshold)
    line = draft("bourbon")
    bought = fitted.match(line, SHOP, history_of({"BOURBON-150": 5}))
    new = fitted.match(line, SHOP, NO_HISTORY)
    assert new.status is bought.status is MatchStatus.MATCHED
    assert new.confidence > 0.9


# ---- rescore ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["surf", "surf 1kg", "parle g 20 wala", "kolget", "Nutella", "MS-0457 tata salt"]
)
def test_rescore_equals_match_exactly(index: CatalogueIndex, text: str):
    calibrator = fit_calibration(Matcher(index), _dev_cases())
    prior = Matcher(index)
    fitted = Matcher(index, calibrator=calibrator, accept_threshold=calibrator.threshold)
    line = draft(text)
    direct = fitted.match(line, SHOP, NO_HISTORY)
    again = fitted.rescore(line, prior.match(line, SHOP, NO_HISTORY))
    assert again == direct


# ---- artifacts --------------------------------------------------------------------------------


def test_load_calibrator_round_trip_and_missing_file(tmp_path: Path, caplog):
    with caplog.at_level(logging.WARNING, logger="thokdesk.matching.fitting"):
        assert load_calibrator(tmp_path, "fake") is None
    assert "hand-set prior" in caplog.text
    calibrator = Calibrator.hand_set()
    calibrator.threshold, calibrator.meta = 0.87, {"arm": "fake", "split": "dev"}
    calibrator.save(calibrator_path(tmp_path, "fake"))
    loaded = load_calibrator(tmp_path, "fake")
    assert loaded is not None
    assert (loaded.threshold, loaded.meta["arm"]) == (0.87, "fake")


def test_load_calibrator_rejects_a_broken_file(tmp_path: Path):
    calibrator_path(tmp_path, "fake").write_text(json.dumps({"x": 1}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_calibrator(tmp_path, "fake")


@pytest.mark.parametrize("arm", ["fake", "no_sie", "default"])
def test_committed_artifacts_are_dev_fitted_listwise_calibrators(arm: str):
    path = calibrator_path(Path(__file__).resolve().parents[2] / "data" / "calibration", arm)
    if not path.is_file():
        pytest.skip(f"{path} not fitted yet")
    calibrator = Calibrator.load(path)
    assert calibrator.meta["split"] == "dev"
    assert calibrator.meta["arm"] == arm
    assert calibrator.fixed == ("history_ordered", "history_share")
    assert calibrator.threshold is not None
    assert PLAUSIBLE_FLOOR <= calibrator.threshold <= NEVER_ACCEPT
