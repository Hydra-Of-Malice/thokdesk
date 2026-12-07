"""Score the scripted conversation dataset through the offline app pipeline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from thokdesk.data import load_world
from thokdesk.eval.scenario_cases import SCENARIO_FILE, load_scenarios
from thokdesk.eval.scenario_runner import run_scenario, scenario_report
from thokdesk.eval.sets import verify_manifest

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    """Run the frozen scenarios and save the report. Return nonzero on a failed check."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--datasets", type=Path, default=ROOT / "eval" / "datasets")
    parser.add_argument("--seed-dir", type=Path, default=ROOT / "data" / "seed")
    parser.add_argument("--calibration-dir", type=Path, default=ROOT / "data" / "calibration")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "runs" / "scenarios-fake.md")
    args = parser.parse_args(argv)

    world = load_world(args.seed_dir)
    problems = verify_manifest(args.datasets, world)
    if problems:
        print("Dataset verification failed:", *problems, sep="\n", file=sys.stderr)
        return 1
    cases = load_scenarios(args.datasets / SCENARIO_FILE)
    results = [
        run_scenario(
            case,
            world,
            calibration_dir=args.calibration_dir,
            photo_dir=args.datasets / "scenario_media",
        )
        for case in cases
    ]
    report = scenario_report(results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8", newline="\n")
    print(report, end="")
    return int(not all(result.passed for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
