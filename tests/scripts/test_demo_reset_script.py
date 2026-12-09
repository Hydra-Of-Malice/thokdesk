"""Tests for scripts/demo_reset.py.

All tests monkeypatch ``scripts.demo_reset._post`` with a stub that returns
controlled ``(status, body)`` pairs, so no real HTTP connection is made and
the token is never sent anywhere.
"""

from __future__ import annotations

import importlib
import json
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

# The scripts/ directory is not a package, so we load it by path.
_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("demo_reset", _SCRIPTS_DIR / "demo_reset.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


demo_reset = _load_module()

_NO_SLEEP = lambda _: None  # noqa: E731


def test_success(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """REQ-1: 200 → prints JSON and exits 0."""
    body = json.dumps({"expired": [], "cancelled": [], "stock_restored": 42}).encode()
    monkeypatch.setattr(demo_reset, "_post", lambda *_a, **_kw: (200, body))
    code = demo_reset.call_reset("https://example.com", "tok", sleep_fn=_NO_SLEEP)
    assert code == 0
    out = capsys.readouterr().out
    parsed = json.loads(out)
    assert parsed["stock_restored"] == 42


def test_401_exits_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    """REQ-2: 4xx → exit 1."""
    monkeypatch.setattr(demo_reset, "_post", lambda *_a, **_kw: (401, b"Unauthorized"))
    code = demo_reset.call_reset("https://example.com", "tok", sleep_fn=_NO_SLEEP)
    assert code == 1


def test_retry_on_503_then_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-3: 503 on first attempt → retry → 200 on second attempt → exit 0."""
    calls: list[int] = []
    good_body = json.dumps({"expired": [], "cancelled": [], "stock_restored": 1}).encode()

    def stub(*_a: Any, **_kw: Any) -> tuple[int, bytes]:
        calls.append(1)
        return (503, b"Service Unavailable") if len(calls) == 1 else (200, good_body)

    monkeypatch.setattr(demo_reset, "_post", stub)
    code = demo_reset.call_reset("https://example.com", "tok", sleep_fn=_NO_SLEEP)
    assert code == 0
    assert len(calls) == 2


def test_retry_on_503_then_503_exits_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    """REQ-3: two consecutive 503s → exit 1."""
    monkeypatch.setattr(demo_reset, "_post", lambda *_a, **_kw: (503, b"err"))
    code = demo_reset.call_reset("https://example.com", "tok", sleep_fn=_NO_SLEEP)
    assert code == 1


def test_retry_on_connection_error_then_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-3: URLError on first attempt → retry → 200 on second → exit 0."""
    calls: list[int] = []
    good_body = json.dumps({"expired": [], "cancelled": [], "stock_restored": 5}).encode()

    def stub(*_a: Any, **_kw: Any) -> tuple[int, bytes]:
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.URLError("connection refused")
        return (200, good_body)

    monkeypatch.setattr(demo_reset, "_post", stub)
    code = demo_reset.call_reset("https://example.com", "tok", sleep_fn=_NO_SLEEP)
    assert code == 0
    assert len(calls) == 2


def test_token_never_in_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-4: the token value never appears in stdout or stderr regardless of outcome."""
    secret = "super-secret-token-xyz"
    # Try a failure path so error output is generated too.
    monkeypatch.setattr(demo_reset, "_post", lambda *_a, **_kw: (401, b"bad"))
    demo_reset.call_reset("https://example.com", secret, sleep_fn=_NO_SLEEP)
    captured = capsys.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err


def test_token_never_in_stdout_on_success(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """REQ-4: token also absent from output on the success path."""
    secret = "another-secret-token"
    body = json.dumps({"expired": [], "cancelled": [], "stock_restored": 0}).encode()
    monkeypatch.setattr(demo_reset, "_post", lambda *_a, **_kw: (200, body))
    demo_reset.call_reset("https://example.com", secret, sleep_fn=_NO_SLEEP)
    captured = capsys.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err


def test_default_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """REQ-5: when THOKDESK_URL is absent, the default URL is used."""
    seen_urls: list[str] = []
    good_body = json.dumps({"expired": [], "cancelled": [], "stock_restored": 0}).encode()

    def stub(base_url: str, *_a: Any, **_kw: Any) -> tuple[int, bytes]:
        seen_urls.append(base_url)
        return (200, good_body)

    monkeypatch.setattr(demo_reset, "_post", stub)
    # Remove THOKDESK_URL from env if set, then call main via call_reset with the default.
    monkeypatch.delenv("THOKDESK_URL", raising=False)
    monkeypatch.setenv("DEMO_RESET_TOKEN", "tok")

    # Exercise the env-reading path via main() by patching sys.exit.
    exit_calls: list[int] = []
    monkeypatch.setattr(sys, "exit", exit_calls.append)
    demo_reset.main()

    assert seen_urls == [demo_reset.DEFAULT_URL]
    assert exit_calls == [0]
