"""Score the frozen eval sets against one pipeline arm and write the proof table.

Usage::

    .venv/Scripts/python.exe scripts/run_eval.py --arm default|no_sie|fake
        [--split test|dev|all] [--tasks matching,orders,negotiation,guard]
        [--calibrator auto|artifact|refit|prior]
        [--compare eval/runs/a.json eval/runs/b.json]

Refuses to run if ``eval/datasets`` no longer matches ``MANIFEST.json``.

The matcher's calibrator (``--calibrator``, default ``auto``):

* ``artifact``: the production artifact ``<calibration_dir>/<arm>.json`` written by
  ``scripts/fit_calibrator.py`` on the dev split, so the eval scores exactly what the app runs.
  It must record a dev-split fit on the current matching set.
* ``refit``: fit now on the dev matching cases with ``matching.fit_calibration``, the procedure
  that script runs (on the dev split itself the numbers are then in-sample).
* ``prior``: the hand-set prior and the configured threshold (the app without an artifact).
* ``auto``: ``artifact`` if the file exists and is current, else ``refit`` on the test split and
  ``prior`` on the others. Either way the test split is never scored with anything fitted on it.

Writes ``eval/runs/<arm>-<split>.json`` and ``.md``, both naming the calibrator used.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from thokdesk.config import get_settings
from thokdesk.data import load_world
from thokdesk.eval import EvalReport, MatchingCase, Split, load_dataset, render_comparison, run
from thokdesk.eval.report import render_markdown, write_report
from thokdesk.eval.sets import DATASET_FILES, verify_manifest
from thokdesk.matching import Calibrator, calibrator_path

ROOT = Path(__file__).resolve().parents[1]


def _stale(path: Path, datasets: Path) -> str | None:
    """Why the saved calibrator at ``path`` cannot be scored, or ``None`` if it can."""
    if not path.is_file():
        return "no such file"
    meta = Calibrator.load(path).meta
    if meta.get("split") != "dev":
        return "it does not record a fit on the dev split"
    manifest = json.loads((datasets / "MANIFEST.json").read_text(encoding="utf-8"))
    if meta.get("matching_sha256") != manifest["files"][DATASET_FILES["matching"]]["sha256"]:
        return "it was fitted on a different matching set; run scripts/fit_calibrator.py again"
    return None


def main(argv: list[str] | None = None) -> int:
    """Run the eval (or compare saved runs). Returns a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--arm", default="default", choices=["default", "no_sie", "fake"])
    parser.add_argument("--split", default="test", choices=["test", "dev", "all"])
    parser.add_argument("--tasks", default=",".join(DATASET_FILES))
    parser.add_argument("--datasets", type=Path, default=ROOT / "eval" / "datasets")
    parser.add_argument("--seed-dir", type=Path, default=ROOT / "data" / "seed")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "runs")
    parser.add_argument(
        "--calibrator", default="auto", choices=["auto", "artifact", "refit", "prior"]
    )
    parser.add_argument("--calibration-dir", type=Path, help="default: settings.calibration_dir")
    parser.add_argument("--compare", nargs="+", type=Path, help="saved run JSON files")
    args = parser.parse_args(argv)

    if args.compare:
        reports = [
            EvalReport.model_validate_json(p.read_text(encoding="utf-8")) for p in args.compare
        ]
        print(render_comparison(reports))
        return 0

    world = load_world(args.seed_dir)
    problems = verify_manifest(args.datasets, world)
    if problems:
        print("Datasets do not match MANIFEST.json:", *problems, sep="\n  ", file=sys.stderr)
        return 1

    split = None if args.split == "all" else Split(args.split)
    cases = []
    for task in args.tasks.split(","):
        loaded = load_dataset(args.datasets / DATASET_FILES[task.strip()])
        cases += [c for c in loaded if split is None or c.split == split]
    dev_matching = [
        c
        for c in load_dataset(args.datasets / DATASET_FILES["matching"])
        if isinstance(c, MatchingCase) and c.split == Split.DEV
    ]

    directory = args.calibration_dir or Path(get_settings().calibration_dir)
    path = calibrator_path(directory, args.arm)
    stale = _stale(path, args.datasets)
    mode = args.calibrator
    if mode == "auto":
        mode = "artifact" if not stale else "refit" if split is Split.TEST else "prior"
        if path.is_file() and stale:
            print(f"Ignoring {path}: {stale}", file=sys.stderr)
    if mode == "artifact" and stale:
        print(f"Cannot use {path}: {stale}", file=sys.stderr)
        return 1
    source = {
        "artifact": f"artifact {path} (fitted on the dev split by scripts/fit_calibrator.py)",
        "refit": f"fitted now on {len(dev_matching)} dev matching cases (matching.fit_calibration)",
        "prior": "hand-set prior with the configured accept threshold (no fitted calibrator)",
    }[mode]
    print(f"Calibrator: {source}")

    report = run(
        cases,
        arm=args.arm,
        world=world,
        calibration_cases=dev_matching if mode == "refit" else (),
        calibrator_path=path if mode == "artifact" else None,
        split=args.split,
    )
    json_path, md_path = write_report(report, args.out, f"{args.arm}-{args.split}")
    note = f"\nCalibrator: {source}\n"
    md_path.write_text(md_path.read_text(encoding="utf-8") + note, encoding="utf-8", newline="\n")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    payload["calibrator"] = {"mode": mode, "source": source}
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(render_markdown(report))
    print(f"Calibrator: {source}")
    print(f"Wrote {json_path} and {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
