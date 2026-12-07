"""``MANIFEST.json``: pins every dataset file, its test split and the world it was built from.

The runner refuses to score against files whose hashes drift from the manifest, so a test split
cannot be edited quietly after a threshold was tuned on dev.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from thokdesk.domain import World
from thokdesk.eval.datasets import EvalCase, Split, dump_case, load_dataset
from thokdesk.eval.scenario_cases import SCENARIO_FILE, load_scenarios

MANIFEST_NAME = "MANIFEST.json"
MANIFEST_VERSION = 1
GENERATOR = "scripts/make_eval_sets.py"
TEST_FRACTION = 0.4


def sha256_bytes(data: bytes) -> str:
    """Hex SHA-256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def world_sha256(world: World) -> str:
    """Hash of the world the labels were derived from."""
    return sha256_bytes(world.model_dump_json().encode("utf-8"))


def frozen_split_sha256(cases: list[EvalCase]) -> str:
    """Hash of the canonical JSON of the test cases only, in file order."""
    text = "".join(dump_case(c) + "\n" for c in cases if c.split == Split.TEST)
    return sha256_bytes(text.encode("utf-8"))


def file_entry(path: Path, cases: list[EvalCase]) -> dict[str, Any]:
    """Manifest entry for one dataset file."""
    return {
        "sha256": sha256_bytes(path.read_bytes()),
        "cases": len(cases),
        "dev": sum(c.split == Split.DEV for c in cases),
        "test": sum(c.split == Split.TEST for c in cases),
        "test_sha256": frozen_split_sha256(cases),
    }


def _entry(path: Path) -> dict[str, Any]:
    if path.name == SCENARIO_FILE:
        return {
            "sha256": sha256_bytes(path.read_bytes()),
            "cases": len(load_scenarios(path)),
            "split": "scenario",
        }
    return file_entry(path, load_dataset(path))


def build_manifest(files: dict[str, Path], world: World, seed: int) -> dict[str, Any]:
    """Manifest for written dataset ``files`` (task name -> path)."""
    entries = {path.name: _entry(path) for path in files.values()}
    return {
        "version": MANIFEST_VERSION,
        "generator": GENERATOR,
        "world_seed": seed,
        "world_sha256": world_sha256(world),
        "split": {
            "dev": round(1 - TEST_FRACTION, 2),
            "test": TEST_FRACTION,
            "method": "stratified; sha256(case_id) order inside each stratum",
        },
        "files": entries,
    }


def write_manifest(out_dir: Path, manifest: dict[str, Any]) -> Path:
    """Write ``MANIFEST.json`` (pretty, UTF-8, LF) and return its path."""
    path = out_dir / MANIFEST_NAME
    path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return path


def verify_manifest(out_dir: str | Path, world: World | None = None) -> list[str]:
    """Problems with the datasets in ``out_dir`` against their manifest; empty means intact."""
    out_dir = Path(out_dir)
    manifest_path = out_dir / MANIFEST_NAME
    if not manifest_path.exists():
        return [f"{manifest_path} is missing"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    problems = []
    if world is not None and manifest.get("world_sha256") != world_sha256(world):
        problems.append("the world differs from the one the labels were built from")
    for name, expected in manifest.get("files", {}).items():
        path = out_dir / name
        if not path.exists():
            problems.append(f"{name} is missing")
            continue
        actual = _entry(path)
        if name != SCENARIO_FILE:
            actual.pop("dev")  # The frozen split and full file hashes pin the dev cases.
        for key in actual:
            if actual[key] != expected.get(key):
                problems.append(
                    f"{name}: {key} is {actual[key]}, manifest says {expected.get(key)}"
                )
    return problems
