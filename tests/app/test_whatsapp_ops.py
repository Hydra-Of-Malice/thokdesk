"""Owner WhatsApp operations backed by signed callbacks and the durable audit log."""

from __future__ import annotations

import json
import logging

import pytest

from tests.app.support import WebClient, sign_body
from thokdesk.app.main import create_app
from thokdesk.app.pipeline import hash_id
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings


def test_delivery_statuses_survive_restart(
    settings: Settings, runtime: Runtime, caplog: pytest.LogCaptureFixture
) -> None:
    settings.owner_dashboard_token = "ops-test-password"
    auth = {"Authorization": "Bearer ops-test-password"}
    recipient = "919800000009"
    statuses = [
        {"status": "sent"},
        {"status": "delivered"},
        {"status": "read"},
        {"status": "read"},
        {"status": "deleted"},
        {
            "status": "failed",
            "id": "wamid.1",
            "recipient_id": recipient,
            "errors": [
                {
                    "code": 131047,
                    "title": "Re-engagement message",
                    "error_data": {"details": f"Closed window for +{recipient}"},
                    "href": "https://example.invalid/errors#131047",
                }
            ],
        },
        {"status": "failed", "id": "wamid.2", "recipient_user_id": "IN.TEST", "errors": []},
    ]
    body = json.dumps({"entry": [{"changes": [{"value": {"statuses": statuses}}]}]}).encode()
    with WebClient(create_app(settings, runtime=runtime)) as web:
        with caplog.at_level(logging.WARNING):
            response = web.post(
                "/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sign_body(body)}
            )
        assert response.status_code == 200
        assert "Closed window" in caplog.text and recipient not in caplog.text
        assert len(runtime.failures) == 2
        metrics = web.get("/ops/metrics", headers=auth).json()
        assert metrics["delivery_statuses"] == {"sent": 1, "delivered": 1, "read": 2}
        assert metrics["delivery_failures"] == metrics["delivery_failures_persisted"] == 2

    restarted = build_runtime(settings, world=runtime.world)
    with WebClient(create_app(settings, runtime=restarted)) as web:
        path = "/api/v1/outbound/failures"
        assert web.get(path).status_code == 401
        first = web.get(path, headers=auth, params={"limit": 1}).json()
        assert [row["message_id"] for row in first["items"]] == ["wamid.2"]
        assert first["items"][0]["hint"] is None
        assert first["items"][0]["details"] is None
        second = web.get(path, headers=auth, params={"after": first["next"]}).json()
        [failure] = second["items"]
        assert second["next"] is None
        assert failure["message_id"] == "wamid.1"
        assert failure["recipient_hash"] == hash_id(recipient)
        assert failure["code"] == 131047 and failure["title"] == "Re-engagement message"
        assert "send 'hi'" in failure["hint"]
        assert failure["details"] == "Closed window for [redacted]"
        assert failure["href"] == "https://example.invalid/errors#131047"
        assert recipient not in json.dumps(restarted.store.audit_log())
        assert restarted.store.verify_audit_chain()
        metrics = web.get("/ops/metrics", headers=auth).json()
        assert metrics["delivery_failures"] == 0
        assert metrics["delivery_failures_persisted"] == 2
        assert metrics["delivery_statuses"] == {"sent": 0, "delivered": 0, "read": 0}
    restarted.store.close()


def test_health_is_owner_only_and_reports_incomplete_config(
    settings: Settings, runtime: Runtime
) -> None:
    settings.owner_dashboard_token = "ops-test-password"
    path = "/api/v1/whatsapp/health"
    with WebClient(create_app(settings, runtime=runtime)) as web:
        assert web.get(path).status_code == 401
        response = web.get(path, headers={"Authorization": "Bearer ops-test-password"})
        assert response.status_code == 200
        assert response.json() == {"configured": False}
