"""Owner approval templates through the real pipeline and mocked WhatsApp transport."""

import json
from collections.abc import Iterator
from datetime import timedelta

import httpx
import pytest

from tests.app.support import CHANNEL_FIXTURES, WebClient, sign_body, webhook_payload
from tests.app.test_routes import confirmed_order
from tests.channels.test_whatsapp_client import PHONE_ID, Recorder, meta_error, ok_send
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.channels.whatsapp import WhatsAppClient
from thokdesk.config import Settings
from thokdesk.domain.world import World

OWNER_WA_ID = "919800000009"
CARD_ID = "wamid.owner-card"


@pytest.fixture
def whatsapp_app(
    settings: Settings, world: World
) -> Iterator[tuple[WebClient, Runtime, Recorder, dict[str, int]]]:
    """Run the application with an offline transport and configurable delivery errors."""
    settings.owner_wa_id = OWNER_WA_ID
    settings.owner_dashboard_token = "secret"
    settings.whatsapp_owner_template = "order_waiting"
    settings.whatsapp_owner_template_lang = "en_US"
    errors: dict[str, int] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        msg_type = payload.get("type")
        if payload.get("to") == OWNER_WA_ID and msg_type in errors:
            return meta_error(400, errors[msg_type])
        return ok_send(CARD_ID if msg_type == "interactive" else "wamid.other")

    recorder = Recorder(respond)
    with httpx.Client(transport=httpx.MockTransport(recorder)) as http:
        runtime = build_runtime(
            settings, world=world, whatsapp=WhatsAppClient("test", PHONE_ID, http=http)
        )
        try:
            with WebClient(create_app(settings, runtime=runtime)) as client:
                yield client, runtime, recorder, errors
        finally:
            runtime.store.close()


def _owner_inbound(client: WebClient, runtime: Runtime, age: timedelta, number: int = 1) -> None:
    payload = json.loads(webhook_payload(OWNER_WA_ID, "Hi", f"wamid.owner-{number}"))
    message = payload["entry"][0]["changes"][0]["value"]["messages"][0]
    message["timestamp"] = str(int((runtime.pipeline.now() - age).timestamp()))
    body = json.dumps(payload).encode()
    assert (
        client.post(
            "/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sign_body(body)}
        ).status_code
        == 200
    )


def _approval(runtime: Runtime) -> str:
    order = confirmed_order(runtime).model_copy(update={"channel": "whatsapp"})
    results = runtime.pipeline.owner_card(runtime.pipeline.stored_decision(order))
    assert results[0].released
    return order.order_id


def _notices(recorder: Recorder) -> list[dict]:
    return [
        body
        for body in recorder.json_bodies()
        if body.get("to") == OWNER_WA_ID and body.get("type") in ("interactive", "template")
    ]


def _template(order_id: str) -> dict:
    return {
        "name": "order_waiting",
        "language": {"code": "en_US"},
        "components": [{"type": "body", "parameters": [{"type": "text", "text": order_id}]}],
    }


def test_uses_template_outside_window(whatsapp_app: tuple) -> None:
    client, runtime, recorder, _ = whatsapp_app
    _owner_inbound(client, runtime, timedelta(hours=25))
    order_id = _approval(runtime)
    [notice] = _notices(recorder)
    assert notice["type"] == "template"
    assert notice["template"] == _template(order_id)


def test_recent_owner_inbound_keeps_card_after_delayed_old_webhook(whatsapp_app: tuple) -> None:
    client, runtime, recorder, _ = whatsapp_app
    _owner_inbound(client, runtime, timedelta(minutes=10))
    _owner_inbound(client, runtime, timedelta(hours=25), number=2)
    _approval(runtime)
    assert [notice["type"] for notice in _notices(recorder)] == ["interactive"]


@pytest.mark.parametrize(
    ("code", "configured", "expected"),
    [
        (131047, True, ["interactive", "template"]),
        (131030, True, ["interactive"]),
        (131047, False, ["interactive"]),
    ],
)
def test_send_error_fallback(
    whatsapp_app: tuple, code: int, configured: bool, expected: list[str]
) -> None:
    client, runtime, recorder, errors = whatsapp_app
    if not configured:
        runtime.settings.whatsapp_owner_template = ""
    _owner_inbound(client, runtime, timedelta(minutes=1))
    errors["interactive"] = code
    order_id = _approval(runtime)
    notices = _notices(recorder)
    assert [notice["type"] for notice in notices] == expected
    if expected[-1] == "template":
        assert notices[-1]["template"] == _template(order_id)
        assert runtime.store.audit_log(order_id)[-1]["event"] == "owner_template_sent"
    else:
        assert runtime.store.audit_log(order_id)[-1]["payload"]["code"] == code


def test_failed_delivery_webhook_falls_back_once(whatsapp_app: tuple) -> None:
    client, runtime, recorder, _ = whatsapp_app
    _owner_inbound(client, runtime, timedelta(minutes=1))
    order_id = _approval(runtime)
    payload = json.loads((CHANNEL_FIXTURES / "statuses.json").read_text())
    failure = payload["entry"][0]["changes"][0]["value"]["statuses"][1]
    failure["id"] = CARD_ID

    # Failures for retailer messages never trigger the owner's template.
    failure["recipient_id"] = "919800000001"
    body = json.dumps(payload).encode()
    assert (
        client.post(
            "/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sign_body(body)}
        ).status_code
        == 200
    )
    assert [notice["type"] for notice in _notices(recorder)] == ["interactive"]

    failure["recipient_id"] = OWNER_WA_ID
    body = json.dumps(payload).encode()
    for _ in range(2):
        assert (
            client.post(
                "/webhook/whatsapp", content=body, headers={"X-Hub-Signature-256": sign_body(body)}
            ).status_code
            == 200
        )
    notices = _notices(recorder)
    assert [notice["type"] for notice in notices] == ["interactive", "template"]
    assert notices[-1]["template"] == _template(order_id)
