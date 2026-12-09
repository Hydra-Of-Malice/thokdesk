"""The Built with Kiro list on /judge must match the folders in .kiro/specs/."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPECS_DIR = ROOT / ".kiro" / "specs"
SPECS_TS = ROOT / "web" / "src" / "judge" / "specs.ts"


def test_judge_specs_list_matches_spec_folders() -> None:
    listed = set(re.findall(r"slug:\s*'([^']+)'", SPECS_TS.read_text(encoding="utf-8")))
    folders = {p.name for p in SPECS_DIR.iterdir() if p.is_dir()}
    assert listed == folders, (
        f"web/src/judge/specs.ts and .kiro/specs/ differ. "
        f"Missing from the list: {sorted(folders - listed)}. "
        f"Listed but no folder: {sorted(listed - folders)}."
    )


def test_every_listed_spec_has_a_purpose() -> None:
    text = SPECS_TS.read_text(encoding="utf-8")
    assert len(re.findall(r"purpose:", text)) == len(re.findall(r"slug:", text))
