"""The eval fits (or loads) the matcher calibrator exactly as production does."""

from __future__ import annotations

from pathlib import Path

import pytest

from thokdesk.data import generate_world
from thokdesk.domain import World
from thokdesk.eval import load_dataset, run
from thokdesk.eval.datasets import MatchingCase
from thokdesk.eval.sets import DATASET_FILES
from thokdesk.eval.systems import PipelineSystems
from thokdesk.matching import Calibrator, fit_calibration
from thokdesk.providers.fakes import fake_provider_set

DATASETS = Path(__file__).resolve().parents[2] / "eval" / "datasets"


@pytest.fixture(scope="module")
def world() -> World:
    return generate_world(7)


@pytest.fixture(scope="module")
def dev() -> list[MatchingCase]:
    cases = load_dataset(DATASETS / DATASET_FILES["matching"])
    return [c for c in cases if isinstance(c, MatchingCase) and c.split == "dev"][:80]


def _systems(world: World) -> PipelineSystems:
    return PipelineSystems(
        world, fake_provider_set(embedder=None, reranker=None), offer_secret=b"test"
    )


def test_calibrate_runs_the_shared_fit_and_installs_its_threshold(world, dev):
    systems = _systems(world)
    shared = fit_calibration(systems.matcher, systems.calibration_cases(dev))
    assert systems.calibrate(dev) == len(dev)
    assert systems.accept_threshold == shared.threshold
    assert systems.matcher.calibrator is systems.calibrator
    assert systems.matcher.accept_threshold == shared.threshold
    assert list(systems.calibrator.weights) == list(shared.weights)
    assert "dev" in systems.calibration_source


def test_calibrate_refuses_non_dev_cases(world, dev):
    test_case = dev[0].model_copy(update={"split": "test"})
    with pytest.raises(ValueError):
        _systems(world).calibrate([test_case])


def test_load_calibration_installs_a_dev_artifact_only(world, dev, tmp_path: Path):
    systems = _systems(world)
    calibrator = fit_calibration(systems.matcher, systems.calibration_cases(dev))
    calibrator.meta.update(split="dev", arm="no_sie")
    path = tmp_path / "no_sie.json"
    calibrator.save(path)
    assert systems.load_calibration(path) == len(dev)
    assert systems.accept_threshold == calibrator.threshold
    assert str(path) in systems.calibration_source

    unknown = Calibrator.hand_set()
    unknown.save(tmp_path / "other.json")
    with pytest.raises(ValueError):
        _systems(world).load_calibration(tmp_path / "other.json")


def test_runner_prefers_the_artifact_over_refitting(world, dev, tmp_path: Path):
    systems = _systems(world)
    calibrator = fit_calibration(systems.matcher, systems.calibration_cases(dev[:40]))
    calibrator.meta.update(split="dev")
    calibrator.threshold = 0.95
    calibrator.save(tmp_path / "a.json")
    report = run(
        dev[40:],
        arm="no_sie",
        world=world,
        systems=systems,
        calibration_cases=dev,
        calibrator_path=tmp_path / "a.json",
        split="dev",
    )
    assert report.matching is not None
    assert report.matching.accept_threshold == 0.95
    assert report.matching.calibrated_on == 40
