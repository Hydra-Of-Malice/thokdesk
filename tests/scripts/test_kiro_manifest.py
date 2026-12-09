"""scripts/kiro_manifest.py: the committed manifest is current and holds no secret."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "kiro_manifest", ROOT / "scripts" / "kiro_manifest.py"
)
assert _spec and _spec.loader
kiro_manifest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(kiro_manifest)


def test_committed_manifest_is_current(capsys: pytest.CaptureFixture[str]) -> None:
    assert kiro_manifest.main(["--check"]) == 0, capsys.readouterr().out


def test_check_fails_when_the_manifest_is_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    stale = tmp_path / "manifest.json"
    stale.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(kiro_manifest, "MANIFEST", stale)
    assert kiro_manifest.main(["--check"]) == 1
    assert (
        "scripts/kiro_manifest.py" in capsys.readouterr().out or "stale" in capsys.readouterr().out
    )


def test_output_is_deterministic() -> None:
    first = kiro_manifest.render(kiro_manifest.build_manifest())
    assert first == kiro_manifest.render(kiro_manifest.build_manifest())
    keys = list(json.loads(first))
    assert keys == sorted(keys)


def test_every_spec_folder_is_listed_with_its_requirements() -> None:
    manifest = kiro_manifest.build_manifest()
    folders = sorted(p.name for p in (ROOT / ".kiro" / "specs").iterdir() if p.is_dir())
    assert [s["slug"] for s in manifest["specs"]] == folders
    for spec in manifest["specs"]:
        assert spec["requirements"], spec["slug"]
        assert spec["ears_count"] > 0 and spec["tasks"], spec["slug"]
        assert len(spec["files"]) <= 12


def test_tools_come_from_the_mcp_server_source() -> None:
    names = [t["name"] for t in kiro_manifest.build_manifest()["mcp_tools"]]
    assert names == [
        "list_waiting_orders",
        "get_order",
        "explain_decision",
        "shop_khata",
        "low_stock",
        "blocked_replies",
    ]
    assert all(t["description"] for t in kiro_manifest.build_manifest()["mcp_tools"])


def test_no_environment_value_reaches_the_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OWNER_DASHBOARD_TOKEN", "tok-secret-value-123")
    monkeypatch.setenv("SIE_API_KEY", "sie-secret-value-456")
    text = kiro_manifest.render(kiro_manifest.build_manifest())
    assert "secret-value" not in text
    server = kiro_manifest.build_manifest()["mcp"][0]
    assert "OWNER_DASHBOARD_TOKEN" in server["env_vars"]
    assert os.environ["OWNER_DASHBOARD_TOKEN"] not in text
