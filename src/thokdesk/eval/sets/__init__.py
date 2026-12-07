"""Builders for the single-message eval sets and scripted conversations.

``build_all`` derives the single-message cases from a ``World``. ``write_all`` writes those
cases and the scripted scenarios as JSONL files and pins their hashes in ``MANIFEST.json``.
Both are deterministic for a given world.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from thokdesk.domain import World
from thokdesk.eval.datasets import EvalCase, write_dataset
from thokdesk.eval.scenario_cases import SCENARIO_FILE
from thokdesk.eval.sets.guard import build_guard_cases
from thokdesk.eval.sets.manifest import build_manifest, verify_manifest, write_manifest
from thokdesk.eval.sets.matching import build_matching_cases
from thokdesk.eval.sets.negotiation import build_negotiation_cases
from thokdesk.eval.sets.orders import build_order_cases
from thokdesk.eval.sets.scenarios import build_scenarios

DATASET_FILES = {
    "matching": "matching.jsonl",
    "orders": "orders.jsonl",
    "negotiation": "negotiation.jsonl",
    "guard": "guard.jsonl",
}


def build_all(world: World) -> dict[str, list[EvalCase]]:
    """Every eval set, keyed by task name."""
    return {
        "matching": list(build_matching_cases(world)),
        "orders": list(build_order_cases(world)),
        "negotiation": list(build_negotiation_cases(world)),
        "guard": list(build_guard_cases(world)),
    }


def write_all(out_dir: str | Path, world: World, *, seed: int) -> dict[str, Any]:
    """Write all sets and ``MANIFEST.json`` under ``out_dir``; returns the manifest."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for task, cases in build_all(world).items():
        files[task] = out / DATASET_FILES[task]
        write_dataset(cases, files[task])
    scenarios = out / SCENARIO_FILE
    scenarios.write_text(
        "".join(case.model_dump_json() + "\n" for case in build_scenarios(world)),
        encoding="utf-8",
        newline="\n",
    )
    files["scenarios"] = scenarios
    manifest = build_manifest(files, world, seed)
    write_manifest(out, manifest)
    return manifest


__all__ = ["DATASET_FILES", "build_all", "verify_manifest", "write_all"]
