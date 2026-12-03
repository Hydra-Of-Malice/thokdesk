"""Fit the matcher's calibrator and accept threshold for one arm on the DEV matching split.

Usage::

    .venv/Scripts/python.exe scripts/fit_calibrator.py --arm fake
    THOKDESK_PROVIDER_MODE=live .venv/Scripts/python.exe scripts/fit_calibrator.py --arm no_sie
    THOKDESK_PROVIDER_MODE=live .venv/Scripts/python.exe scripts/fit_calibrator.py --arm default

Runs ``matching.fit_calibration`` (the procedure the eval runs) on the dev matching cases only and
writes ``<calibration_dir>/<arm>.json``, which the app and ``scripts/run_eval.py`` load. Prints dev
matching numbers for the hand-set prior and for the fitted calibrator, computed from the same
candidates (no extra model calls). Test cases are dropped as soon as the file is loaded: nothing
here runs, prints or fits on them.

The live arms need ``THOKDESK_PROVIDER_MODE=live`` (otherwise the providers would be fakes). Warm
the models first (``python -m thokdesk.cli warm-up``): if the embedder or reranker fails on any
line, the matcher would silently drop that feature, so the fit refuses to save.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from thokdesk.config import get_settings
from thokdesk.data import load_world
from thokdesk.eval import MatchingCase, Split, load_dataset
from thokdesk.eval.predictions import MatchPrediction
from thokdesk.eval.scoring import score_matching
from thokdesk.eval.sets import DATASET_FILES, verify_manifest
from thokdesk.eval.sets.manifest import world_sha256
from thokdesk.eval.systems import PipelineSystems
from thokdesk.matching import Calibrator, Matcher, calibrator_path, fit_calibration

ROOT = Path(__file__).resolve().parents[1]


def _summary(label: str, cases: list[MatchingCase], results: list, threshold: float) -> str:
    preds = [MatchPrediction(r.status, r.sku_id, r.confidence) for r in results]
    m = score_matching(cases, preds)
    return (
        f"{label:<10} threshold {threshold:.4f}  coverage {m.coverage:.3f}  "
        f"selective accuracy {m.selective_accuracy.value}  "
        f"wrong accepts {m.wrong_accept.k}/{m.wrong_accept.n}  "
        f"ambiguous/out-of-catalogue accepted {m.false_accept_unmatchable.k}/"
        f"{m.false_accept_unmatchable.n}  AURC {m.aurc:.4f}"
    )


def _degraded(arm: str, results: list) -> int:
    """Lines whose candidates all lack the arm's model features (a provider failed on them)."""
    if arm != "default":
        return 0
    return sum(
        1
        for r in results
        if r.candidates
        and all(c.features["dense"] == 0.0 and c.features["rerank"] == 0.0 for c in r.candidates)
    )


def main(argv: list[str] | None = None) -> int:
    """Fit and save one arm's calibrator. Returns a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--arm", required=True, choices=["default", "no_sie", "fake"])
    parser.add_argument("--datasets", type=Path, default=ROOT / "eval" / "datasets")
    parser.add_argument("--seed-dir", type=Path, default=ROOT / "data" / "seed")
    parser.add_argument("--out-dir", type=Path, help="default: settings.calibration_dir")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    settings = get_settings()
    if args.arm != "fake" and settings.thokdesk_provider_mode != "live":
        print(f"--arm {args.arm} needs THOKDESK_PROVIDER_MODE=live", file=sys.stderr)
        return 2
    world = load_world(args.seed_dir)
    problems = verify_manifest(args.datasets, world)
    if problems:
        print("Datasets do not match MANIFEST.json:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    dev = [
        c
        for c in load_dataset(args.datasets / DATASET_FILES["matching"])
        if isinstance(c, MatchingCase) and c.split == Split.DEV
    ]

    systems = PipelineSystems.for_arm(world, args.arm)
    matcher = systems.matcher
    cases = systems.calibration_cases(dev)
    results = [matcher.match(c.draft, c.customer, c.history) for c in cases]
    degraded = _degraded(args.arm, results)
    if degraded:
        print(
            f"{degraded} dev lines were matched without the embedder and reranker (a provider "
            "failed); warm the models up and run again. Nothing was saved.",
            file=sys.stderr,
        )
        return 1

    calibrator = fit_calibration(matcher, cases, results=results)
    manifest = json.loads((args.datasets / "MANIFEST.json").read_text(encoding="utf-8"))
    calibrator.meta.update(
        arm=args.arm,
        split="dev",
        matching_sha256=manifest["files"][DATASET_FILES["matching"]]["sha256"],
        world_sha256=world_sha256(world),
        embedder=getattr(systems.providers.embedder, "name", None),
        reranker=getattr(systems.providers.reranker, "name", None),
        fitted_at=datetime.now(tz=UTC).date().isoformat(),
    )
    out = calibrator_path(args.out_dir or settings.calibration_dir, args.arm)
    calibrator.save(out)

    prior = Matcher(
        matcher.index,
        reranker=matcher.reranker,
        calibrator=Calibrator.hand_set(),
        accept_threshold=settings.match_accept_threshold,
        ambiguity_margin=matcher.ambiguity_margin,
    )
    fitted = Matcher(
        matcher.index,
        reranker=matcher.reranker,
        calibrator=calibrator,
        accept_threshold=calibrator.threshold,
        ambiguity_margin=matcher.ambiguity_margin,
    )
    print(f"arm {args.arm}: fitted on {len(cases)} dev matching cases, wrote {out}")
    print("  dev numbers, in-sample (same candidates, no new model calls):")
    for label, m in (("hand-set", prior), ("fitted", fitted)):
        rescored = [m.rescore(c.draft, r) for c, r in zip(cases, results, strict=True)]
        print("  " + _summary(label, dev, rescored, m.accept_threshold))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
