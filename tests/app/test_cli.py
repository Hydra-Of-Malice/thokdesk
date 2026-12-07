"""The ``thokdesk`` command line and the scripted offline demo."""

from __future__ import annotations

import pytest

from thokdesk import cli


def test_parser_knows_the_commands() -> None:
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


def test_whatsapp_cli_uses_the_health_summary_and_subscribes(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    import httpx

    from tests.app.support import WebClient, make_settings
    from thokdesk import config
    from thokdesk.app.main import create_app
    from thokdesk.app.runtime import build_runtime
    from thokdesk.channels.whatsapp_client import WhatsAppClient

    settings = make_settings(
        "sqlite://",
        whatsapp_access_token="token-for-mock",
        whatsapp_phone_number_id="test-phone",
        whatsapp_business_account_id="test-waba",
        whatsapp_app_id="test-app",
        owner_dashboard_token="ops-test-password",
    )
    requests: list[httpx.Request] = []
    reject_subscription = False

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if path.endswith("/subscribed_apps"):
            if request.method == "POST":
                if reject_subscription:
                    return httpx.Response(
                        400,
                        json={"error": {"code": 100, "message": "Invalid token-for-mock"}},
                    )
                return httpx.Response(200, json={"success": True})
            return httpx.Response(200, json={"data": [{"id": "another-app"}]})
        assert path in {"/v23.0/test-waba", "/v23.0/test-phone"}
        return httpx.Response(200, json={"health_status": {"can_send_message": "AVAILABLE"}})

    from_settings = WhatsAppClient.from_settings
    monkeypatch.setattr(config, "get_settings", lambda: settings)
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(
            WhatsAppClient, "from_settings", lambda settings: from_settings(settings, http=http)
        )
        rt = build_runtime(settings)
        with WebClient(create_app(settings, runtime=rt)) as web:
            response = web.get(
                "/api/v1/whatsapp/health",
                headers={"Authorization": "Bearer ops-test-password"},
            )
            assert response.status_code == 200
            assert response.json()["can_send_message"] == "AVAILABLE"
            assert response.json()["app_subscribed"] is False
        rt.store.close()
        assert cli.main(["whatsapp", "health"]) == 0
        assert json.loads(capsys.readouterr().out) == response.json()
        assert cli.main(["whatsapp", "subscribe"]) == 0
        assert "Subscribed" in capsys.readouterr().out
        assert requests[-1].method == "POST"
        reject_subscription = True
        assert cli.main(["whatsapp", "subscribe"]) == 1
        error = capsys.readouterr().err
        assert "code 100" in error and "token-for-mock" not in error
