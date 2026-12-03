"""Score the frozen eval sets against one pipeline arm and write the proof table.

Usage::

    .venv/Scripts/python.exe scripts/run_eval.py --arm default|no_sie|fake
        [--split test|dev|all] [--tasks matching,orders,negotiation,guard]
        [--compare eval/runs/a.json eval/runs/b.json]

Refuses to run if ``eval/datasets`` no longer matches ``MANIFEST.json``. On the test split the
matcher's calibrator and threshold are fitted on the dev matching cases first. Writes
``eval/runs/<arm>-<split>.json`` and ``.md``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from thokdesk.data import load_world
from thokdesk.eval import EvalReport, MatchingCase, Split, load_dataset, render_comparison, run
from thokdesk.eval.report import render_markdown, write_report
from thokdesk.eval.sets import DATASET_FILES, verify_manifest

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    """Run the eval (or compare saved runs). Returns a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--arm", default="default", choices=["default", "no_sie", "fake"])
    parser.add_argument("--split", default="test", choices=["test", "dev", "all"])
    parser.add_argument("--tasks", default=",".join(DATASET_FILES))
    parser.add_argument("--datasets", type=Path, default=ROOT / "eval" / "datasets")
    parser.add_argument("--seed-dir", type=Path, default=ROOT / "data" / "seed")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "runs")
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
    cases, calibration = [], []
    for task in args.tasks.split(","):
        loaded = load_dataset(args.datasets / DATASET_FILES[task.strip()])
        cases += [c for c in loaded if split is None or c.split == split]
        if split is Split.TEST:
            calibration += [
                c for c in loaded if isinstance(c, MatchingCase) and c.split == Split.DEV
            ]

    report = run(cases, arm=args.arm, world=world, calibration_cases=calibration, split=args.split)
    json_path, md_path = write_report(report, args.out, f"{args.arm}-{args.split}")
    print(render_markdown(report))
    print(f"Wrote {json_path} and {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
