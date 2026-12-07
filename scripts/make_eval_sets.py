"""Regenerate the labelled eval sets under ``eval/datasets`` (deterministic).

Usage::

    .venv/Scripts/python.exe scripts/make_eval_sets.py [--seed 7] [--out eval/datasets]

Builds the world from ``--seed`` (the same world as ``data/seed``), derives every case from it,
writes the four single-message sets, ``scenarios.jsonl``, and a
``MANIFEST.json`` with their SHA-256 hashes.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from thokdesk.data import generate_world
from thokdesk.eval.sets import write_all

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    """Build and write all eval sets. Returns a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "datasets")
    args = parser.parse_args(argv)

    manifest = write_all(args.out, generate_world(args.seed), seed=args.seed)
    for name, entry in manifest["files"].items():
        split = entry.get("split") or f"dev {entry['dev']}, test {entry['test']}"
        print(f"{name}: {entry['cases']} cases ({split})")
    print(f"Manifest written to {args.out / 'MANIFEST.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
