"""Signed Twilio callbacks through the durable inbox, pipeline and mocked Sandbox."""

import base64
import hmac
from collections.abc import Iterator
from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest

from tests.app.support import WebClient, sign_body, webhook_payload
from tests.app.test_routes import confirmed_order
from tests.channels.test_twilio_client import ACCOUNT, CALLBACK, FROM, MEDIA_URL, TOKEN
from tests.channels.test_whatsapp_client import Recorder
from thokdesk.app.demo import order_text, pick_shop
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.channels.buttons import sign_button, verify_button
from thokdesk.channels.twilio_client import TwilioClient
from thokdesk.channels.whatsapp import DeliveryFailure
from thokdesk.config import Settings
from thokdesk.domain.enums import InputKind, OrderStatus, ReasonCode
from thokdesk.domain.messages import Button, InboundMessage
from thokdesk.domain.world import World

BASE = "https://desk.example"
WEBHOOK = "/webhook/twilio"
STATUS = f"{WEBHOOK}/status"
SHOP = "919800000001"
OWNER = "919800000009"
type TwilioApp = tuple[WebClient, Runtime, Recorder]


@pytest.fixture
def twilio_app(
    settings: Settings, world: World, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TwilioApp]:
    """Wire the selected Twilio transport with an offline HTTP recorder."""
    settings.whatsapp_provider = "twilio"
    settings.twilio_account_sid = ACCOUNT
    settings.twilio_auth_token = TOKEN
    settings.twilio_whatsapp_from = FROM
    settings.twilio_status_callback_url = CALLBACK
    settings.public_base_url = BASE + "/"
    settings.owner_wa_id = OWNER
    settings.owner_dashboard_token = "test-owner-token"
    settings.whatsapp_owner_template = "order_waiting"

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert str(request.url) == MEDIA_URL
            return httpx.Response(200, content=b"voice", headers={"Content-Type": "audio/ogg"})
        return httpx.Response(201, json={"sid": "SMsent"})

    recorder = Recorder(respond)
    with httpx.Client(transport=httpx.MockTransport(recorder)) as http:
        factory = TwilioClient.from_settings
        monkeypatch.setattr(
            TwilioClient,
            "from_settings",
            lambda settings, **kwargs: factory(settings, http=http, **kwargs),
        )
        runtime = build_runtime(settings, world=world)
        assert isinstance(runtime.whatsapp, TwilioClient)
        try:
            with WebClient(create_app(settings, runtime=runtime)) as client:
                yield client, runtime, recorder
        finally:
            runtime.store.close()


def _form(sender: str, body: str, sid: str) -> dict[str, str]:
    return {
        "From": f"whatsapp:+{sender}",
        "MessageSid": sid,
        "Body": body,
        "NumMedia": "0",
        "ProfileName": "Kirana Shop",
    }


def _signature(url: str, data: dict[str, str]) -> dict[str, str]:
    signed = url + "".join(name + data[name] for name in sorted(data))
    mac = hmac.digest(TOKEN.encode(), signed.encode(), "sha1")
    return {"X-Twilio-Signature": base64.b64encode(mac).decode()}


def _post(
    client: WebClient, form: dict[str, str], path: str = WEBHOOK, *, base: str = BASE
) -> httpx.Response:
    return client.post(path, data=form, headers=_signature(base + path, form))


def test_webhook_verifies_public_url_enqueues_text_once_and_returns_twiml(
    twilio_app: TwilioApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, runtime, recorder = twilio_app
    handled: list[InboundMessage] = []

    def handle(message: InboundMessage, media: bytes | None, *, already_claimed: bool) -> None:
        assert media is None and already_claimed
        handled.append(message)

    monkeypatch.setattr(runtime.pipeline, "handle", handle)
    form = _form(SHOP, "दो पेटी + चाय", "SMtext")
    path = f"{WEBHOOK}?tenant=a%2Bb"
    for _ in range(2):
        response = _post(client, form, path)
        assert (response.status_code, response.text) == (200, "<Response/>")
        assert response.headers["content-type"] == "application/xml"
    assert runtime.worker.wait_idle(5)
    [message] = handled
    assert (message.message_id, message.sender_id, message.sender_name, message.text) == (
        "SMtext",
        SHOP,
        "Kirana Shop",
        form["Body"],
    )
    assert runtime.store.inbox_counts()["done"] == 1
    assert recorder.requests == []


def test_webhook_fails_closed_on_missing_or_invalid_signature(twilio_app: TwilioApp) -> None:
    client, runtime, recorder = twilio_app
    form = _form(SHOP, "2 peti", "SMinvalid")
    for headers in (
        {},
        {"X-Twilio-Signature": "invalid"},
        _signature("http://testserver" + WEBHOOK, form),
    ):
        assert client.post(WEBHOOK, data=form, headers=headers).status_code == 403
    assert runtime.store.inbox_counts()["pending"] == 0
    assert runtime.store.inbox_counts()["done"] == 0
    assert recorder.requests == []


def test_webhook_uses_request_url_without_public_base_and_downloads_voice(
    twilio_app: TwilioApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, runtime, recorder = twilio_app
    runtime.settings.public_base_url = ""
    handled: list[tuple[InputKind, bytes | None]] = []

    def handle(message: InboundMessage, media: bytes | None, *, already_claimed: bool) -> None:
        assert already_claimed
        handled.append((message.kind, media))

    monkeypatch.setattr(runtime.pipeline, "handle", handle)
    form = {
        **_form(SHOP, "", "SMvoice"),
        "NumMedia": "1",
        "MediaUrl0": MEDIA_URL,
        "MediaContentType0": "audio/ogg",
    }
    assert _post(client, form, base="http://testserver").status_code == 200
    assert runtime.worker.wait_idle(5)
    assert handled == [(InputKind.VOICE, b"voice")]
    [request] = recorder.requests
    assert request.headers["Authorization"].startswith("Basic ")


@pytest.mark.parametrize("status", ["failed", "undelivered"])
def test_signed_delivery_failure_is_recorded(twilio_app: TwilioApp, status: str) -> None:
    client, runtime, recorder = twilio_app
    form = {
        "MessageSid": "SMfailed",
        "To": f"whatsapp:+{SHOP}",
        "MessageStatus": status,
        "ErrorCode": "63016",
        "ErrorMessage": "Outside the WhatsApp service window",
    }
    assert client.post(STATUS, data=form).status_code == 403
    assert _post(client, {**form, "MessageStatus": "delivered"}, STATUS).status_code == 200
    assert not runtime.failures
    assert _post(client, form, STATUS).status_code == 200
    assert list(runtime.failures) == [
        DeliveryFailure("SMfailed", SHOP, 63016, "Outside the WhatsApp service window")
    ]
    assert recorder.requests == []


def test_numbered_shop_reply_and_owner_title_use_the_same_signed_approval_flow(
    twilio_app: TwilioApp,
) -> None:
    client, runtime, recorder = twilio_app
    shop = pick_shop(runtime)
    assert _post(client, _form(shop.wa_id, order_text(runtime, shop), "SMorder")).status_code == 200
    assert runtime.worker.wait_idle(5)
    [order] = runtime.store.list_orders(OrderStatus.AWAITING_CUSTOMER_CONFIRMATION)
    options = runtime.store.twilio_options(shop.wa_id)
    assert options is not None
    confirm = verify_button(options["1"][0].id, runtime.pipeline.secret)
    assert confirm is not None and confirm.action == "confirm"
    assert confirm.is_current(order.order_id, order.version)

    assert _post(client, _form(shop.wa_id, "1", "SMconfirm")).status_code == 200
    assert runtime.worker.wait_idle(5)
    [waiting] = runtime.store.list_orders(OrderStatus.AWAITING_OWNER_APPROVAL)
    assert waiting.order_id == order.order_id
    cards = [
        fields["Body"][0]
        for request in recorder.requests
        if (fields := parse_qs(request.content.decode()))["To"] == [f"whatsapp:+{OWNER}"]
    ]
    assert any("Reply 1 to Approve" in card for card in cards)

    assert _post(client, _form(shop.wa_id, "1", "SMrepeat")).status_code == 200
    assert runtime.worker.wait_idle(5)
    assert runtime.store.get_order(order.order_id) == waiting
    assert any(
        event["event"] == "button_rejected" for event in runtime.store.audit_log(order.order_id)
    )

    owner_reply = {**_form(OWNER, "", "SMapprove"), "ButtonText": "aPpRoVe"}
    assert _post(client, owner_reply).status_code == 200
    assert runtime.worker.wait_idle(5)
    approved = runtime.store.get_order(order.order_id)
    assert approved is not None and approved.status is OrderStatus.APPROVED


def test_expired_number_cannot_approve_a_still_current_order(twilio_app: TwilioApp) -> None:
    client, runtime, recorder = twilio_app
    order = confirmed_order(runtime)
    payload = sign_button(order.order_id, order.version, "approve", runtime.pipeline.secret)
    number = runtime.store.allocate_twilio_reply_numbers(OWNER, 1)
    runtime.store.remember_twilio_options(
        OWNER, number, [Button(id=payload, title="Approve")], ttl=timedelta(seconds=0)
    )

    assert _post(client, _form(OWNER, str(number), "SMexpired")).status_code == 200
    assert runtime.worker.wait_idle(5)
    assert runtime.store.get_order(order.order_id) == order
    [reply] = recorder.requests
    assert "out of date" in parse_qs(reply.content.decode())["Body"][0]
    [entry] = [event for event in runtime.store.audit_log() if event["event"] == "button_rejected"]
    assert entry["payload"]["reason"] == ReasonCode.STALE_BUTTON


def test_meta_provider_accepts_meta_webhook_and_refuses_twilio(
    client: WebClient, runtime: Runtime
) -> None:
    assert runtime.settings.whatsapp_provider == "meta"
    runtime.settings.twilio_auth_token = TOKEN
    meta = webhook_payload(SHOP, "2 peti", "wamid.meta-regression")
    assert (
        client.post(
            "/webhook/whatsapp", content=meta, headers={"X-Hub-Signature-256": sign_body(meta)}
        ).status_code
        == 200
    )
    assert (
        _post(client, _form(SHOP, "1", "SMdisabled"), base="http://testserver").status_code == 403
    )
    assert runtime.worker.wait_idle(5)
    assert runtime.store.inbox_counts()["done"] == 1
