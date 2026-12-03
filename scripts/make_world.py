"""Regenerate the synthetic world under ``data/seed`` (deterministic).

Usage::

    .venv/Scripts/python.exe scripts/make_world.py [--seed 7] [--out data/seed]

Refuses to write if any world check fails.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from thokdesk.data import generate_world, world_problems, write_world

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    """Generate, check and write the world. Returns a process exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "seed")
    args = parser.parse_args(argv)

    world = generate_world(args.seed)
    problems = world_problems(world)
    if problems:
        print("World checks failed:", *problems, sep="\n  ", file=sys.stderr)
        return 1
    write_world(world, args.out)
    print(
        f"Wrote {args.out}: {len(world.catalogue.skus)} SKUs, {len(world.customers)} customers, "
        f"{len(world.invoices)} invoices, {len(world.histories)} histories."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
