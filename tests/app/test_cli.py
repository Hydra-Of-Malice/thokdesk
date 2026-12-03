"""The ``thokdesk`` command line and the scripted offline demo."""

from __future__ import annotations

import pytest

from thokdesk import cli


def test_parser_knows_the_three_commands() -> None:
    parser = cli.build_parser()
    assert parser.parse_args(["serve", "--port", "9000"]).port == 9000
    assert parser.parse_args(["warm-up", "--arm", "fake"]).arm == "fake"
    assert parser.parse_args(["demo"]).command == "demo"
    with pytest.raises(SystemExit):
        parser.parse_args([])


def test_warm_up_rejects_an_unknown_arm(capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("thokdesk.providers")
    assert cli.main(["warm-up", "--arm", "nope"]) == 2
    assert "unknown arm" in capsys.readouterr().err


def test_warm_up_prints_each_step_and_fails_on_any_failure(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    providers = pytest.importorskip("thokdesk.providers")
    monkeypatch.setattr(providers, "warm_up", lambda p: {"embedder": 12.0, "guard": float("nan")})
    assert cli.main(["warm-up", "--arm", "fake"]) == 1
    out = capsys.readouterr().out
    assert "embedder" in out and "FAILED" in out
    monkeypatch.setattr(providers, "warm_up", lambda p: {"embedder": 12.0})
    assert cli.main(["warm-up", "--arm", "fake"]) == 0


def test_demo_runs_offline_end_to_end() -> None:
    for name in ("orders", "rules", "pricing", "replies", "matching", "intake", "parsing"):
        pytest.importorskip(f"thokdesk.{name}")
    from thokdesk.app.demo import run_demo

    lines = run_demo()
    text = "\n".join(lines)
    assert "owner taps: Approve" in text
    assert "is now approved" in text
    assert "kill_switch_on" in text
    assert "audit chain intact: True" in text
