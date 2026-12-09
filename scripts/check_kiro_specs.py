"""Check that every Kiro spec folder is complete.

Each folder under .kiro/specs/ needs requirements.md, design.md and tasks.md.
requirements.md must contain "SHALL" and tasks.md must have no unticked task.
Exits 1 with one line per problem, or 0 when every spec passes.

    uv run python scripts/check_kiro_specs.py [specs_dir]
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SPECS_DIR = ROOT / ".kiro" / "specs"
REQUIRED_FILES = ("requirements.md", "design.md", "tasks.md")


def spec_folders(specs_dir: Path) -> list[Path]:
    if not specs_dir.is_dir():
        return []
    return sorted(p for p in specs_dir.iterdir() if p.is_dir())


def check(specs_dir: Path) -> list[str]:
    """Return one message per problem found; an empty list means all specs pass."""
    problems: list[str] = []
    for folder in spec_folders(specs_dir):
        for name in REQUIRED_FILES:
            if not (folder / name).is_file():
                problems.append(f"{folder.name}: missing {name}")
        requirements = folder / "requirements.md"
        if requirements.is_file() and "SHALL" not in requirements.read_text(encoding="utf-8"):
            problems.append(
                f'{folder.name}/requirements.md: no "SHALL" found (write EARS requirements)'
            )
        tasks = folder / "tasks.md"
        if tasks.is_file():
            for number, line in enumerate(tasks.read_text(encoding="utf-8").splitlines(), start=1):
                if "- [ ]" in line:
                    problems.append(
                        f"{folder.name}/tasks.md:{number}: unticked task: {line.strip()}"
                    )
    return problems


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    specs_dir = Path(args[0]) if args else DEFAULT_SPECS_DIR
    problems = check(specs_dir)
    if problems:
        print(f"Kiro spec check failed ({len(problems)} problem(s)):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"Kiro spec check passed: {len(spec_folders(specs_dir))} spec(s) in {specs_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
