"""The pinned conversation labels and real offline app pipeline agree step by step."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from thokdesk.data import load_world
from thokdesk.domain import World
from thokdesk.eval.scenario_cases import SCENARIO_FILE, Scenario, load_scenarios
from thokdesk.eval.scenario_runner import run_scenario
from thokdesk.eval.sets import verify_manifest, write_all

ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "eval" / "datasets"
SCENARIOS = load_scenarios(DATASETS / SCENARIO_FILE)


@pytest.fixture(scope="module")
def world() -> World:
    return load_world(ROOT / "data" / "seed")


def test_scenarios_cover_every_category_with_unique_ids() -> None:
    counts = Counter(case.category for case in SCENARIOS)
    assert counts == {
        "clarification": 4,
        "credit_hold": 4,
        "owner_edit": 4,
        "owner_reject": 4,
        "pdf": 4,
        "photo": 4,
        "stale_tap": 4,
        "voice": 4,
    }
    assert len({case.case_id for case in SCENARIOS}) == len(SCENARIOS)


def test_manifest_detects_scenario_label_drift(tmp_path: Path, world: World) -> None:
    write_all(tmp_path, world, seed=7)
    target = tmp_path / SCENARIO_FILE
    original = target.read_text(encoding="utf-8")
    target.write_text(original.replace('"shop_reply":"readback"', '"shop_reply":"info"', 1))
    assert any(
        f"{SCENARIO_FILE}: sha256" in problem for problem in verify_manifest(tmp_path, world)
    )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[case.case_id for case in SCENARIOS])
def test_scenario_replays_with_fake_providers(scenario: Scenario, world: World) -> None:
    result = run_scenario(
        scenario,
        world,
        calibration_dir=ROOT / "data" / "calibration",
        photo_dir=DATASETS / "scenario_media",
    )
    assert result.passed, result.findings
