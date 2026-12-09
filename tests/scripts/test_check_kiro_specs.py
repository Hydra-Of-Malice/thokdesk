"""scripts/check_kiro_specs.py: each outcome of the Kiro spec check."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "check_kiro_specs", ROOT / "scripts" / "check_kiro_specs.py"
)
assert _spec and _spec.loader
check_kiro_specs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_kiro_specs)


def make_spec(
    base: Path,
    name: str = "demo",
    requirements: str | None = "WHEN a, THE SYSTEM SHALL b.\n",
    design: str | None = "# Design\n",
    tasks: str | None = "- [x] done\n",
) -> Path:
    folder = base / name
    folder.mkdir(parents=True)
    for filename, text in (
        ("requirements.md", requirements),
        ("design.md", design),
        ("tasks.md", tasks),
    ):
        if text is not None:
            (folder / filename).write_text(text, encoding="utf-8")
    return folder


def test_complete_spec_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_spec(tmp_path)
    assert check_kiro_specs.main([str(tmp_path)]) == 0
    assert "1 spec(s)" in capsys.readouterr().out


@pytest.mark.parametrize("missing", ["requirements", "design", "tasks"])
def test_missing_file_fails_and_names_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], missing: str
) -> None:
    make_spec(tmp_path, **{missing: None})
    assert check_kiro_specs.main([str(tmp_path)]) == 1
    assert f"demo: missing {missing}.md" in capsys.readouterr().out


def test_requirements_without_shall_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_spec(tmp_path, requirements="The desk should do things.\n")
    assert check_kiro_specs.main([str(tmp_path)]) == 1
    assert "demo/requirements.md" in capsys.readouterr().out


def test_unticked_task_fails_with_line_number(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    make_spec(tmp_path, tasks="- [x] one\n- [ ] two\n")
    assert check_kiro_specs.main([str(tmp_path)]) == 1
    assert "demo/tasks.md:2" in capsys.readouterr().out


def test_reports_every_problem_across_specs(tmp_path: Path) -> None:
    make_spec(tmp_path, "a", design=None)
    make_spec(tmp_path, "b", tasks="- [ ] open\n")
    assert len(check_kiro_specs.check(tmp_path)) == 2


def test_repository_specs_pass() -> None:
    assert check_kiro_specs.check(ROOT / ".kiro" / "specs") == []
