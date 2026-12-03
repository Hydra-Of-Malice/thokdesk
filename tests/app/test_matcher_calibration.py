"""The app's matcher uses the fitted calibrator for its provider mode, or falls back loudly."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.app.support import make_settings
from thokdesk.app.pipeline import Pipeline
from thokdesk.domain import World
from thokdesk.matching import Calibrator, calibrator_path
from thokdesk.providers.fakes import fake_provider_set

REPO_CALIBRATION = Path(__file__).resolve().parents[2] / "data" / "calibration"


def _pipeline(world: World, **settings: Any) -> Pipeline:
    return Pipeline(world, None, fake_provider_set(), make_settings("sqlite://", **settings))


def _saved(directory: Path, arm: str, threshold: float) -> Calibrator:
    calibrator = Calibrator.hand_set()
    calibrator.bias = -8.0  # distinguishable from the prior
    calibrator.threshold = threshold
    calibrator.meta = {"arm": arm, "split": "dev"}
    calibrator.save(calibrator_path(directory, arm))
    return calibrator


def test_matcher_falls_back_to_the_prior_without_an_artifact(world: World, tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        matcher = _pipeline(world, calibration_dir=str(tmp_path)).matcher
    assert matcher.accept_threshold == 0.80
    assert matcher.calibrator.bias == Calibrator.hand_set().bias
    assert "no fitted calibrator" in caplog.text


@pytest.mark.parametrize(("mode", "arm"), [("fake", "fake"), ("live", "default")])
def test_matcher_loads_the_artifact_for_its_mode(world: World, tmp_path, mode: str, arm: str):
    saved = _saved(tmp_path, arm, 0.913)
    _saved(tmp_path, "no_sie", 0.5)  # never picked by the app
    pipeline = _pipeline(world, calibration_dir=str(tmp_path), thokdesk_provider_mode=mode)
    matcher = pipeline.matcher
    assert matcher.accept_threshold == 0.913
    assert matcher.calibrator.bias == saved.bias
    assert np.array_equal(matcher.calibrator.weights, saved.weights)


def test_offline_app_uses_the_committed_fake_artifact(world: World):
    path = calibrator_path(REPO_CALIBRATION, "fake")
    if not path.is_file():
        pytest.skip("data/calibration/fake.json not fitted yet")
    matcher = _pipeline(world, calibration_dir=str(REPO_CALIBRATION)).matcher
    assert matcher.accept_threshold == Calibrator.load(path).threshold
