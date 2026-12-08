"""WhatsAppClient against httpx.MockTransport: payload shapes, retries and Meta error codes."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from thokdesk.channels.whatsapp_client import (
    OutsideWindowError,
    RecipientNotAllowedError,
    WhatsAppClient,
    WhatsAppError,
    button_titles,
    split_text,
)
from thokdesk.domain.enums import Language
from thokdesk.domain.messages import Button, OutboundMessage

PHONE_ID = "106540352242922"
MESSAGES_URL = f"https://graph.facebook.com/v23.0/{PHONE_ID}/messages"


class Recorder:
    """A MockTransport handler that records requests and replays scripted responses."""

    def __init__(self, responder: Callable[[httpx.Request], httpx.Response] | None = None):
        self.requests: list[httpx.Request] = []
        self._responder = responder or (lambda _: ok_send())

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._responder(request)

    def json_bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if r.content.startswith(b"{")]


def ok_send(wamid: str = "wamid.OUT1") -> httpx.Response:
    return httpx.Response(200, json={"messaging_product": "whatsapp", "messages": [{"id": wamid}]})


def meta_error(status: int, code: int, message: str = "err") -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": message, "code": code}})


def make_client(recorder: Recorder, sleeps: list[float] | None = None) -> WhatsAppClient:
    sleeps = [] if sleeps is None else sleeps
    return WhatsAppClient(
        "test-token",
        PHONE_ID,
        http=httpx.Client(transport=httpx.MockTransport(recorder)),
        sleep=sleeps.append,
    )


def outbound(text: str = "Namaste", buttons: list[Button] | None = None) -> OutboundMessage:
    return OutboundMessage(
        to="919800000001",
        text=text,
        language=Language.HINGLISH,
        kind="info",
        buttons=buttons or [],
    )


def test_send_text_payload_and_auth() -> None:
    rec = Recorder()
    assert make_client(rec).send(outbound()) == "wamid.OUT1"
    [request] = rec.requests
    assert str(request.url) == MESSAGES_URL
    assert request.headers["Authorization"] == "Bearer test-token"
    body = json.loads(request.content)
    assert body == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "919800000001",
        "type": "text",
        "text": {"body": "Namaste", "preview_url": False},
    }


def test_send_template_payload() -> None:
    rec = Recorder()
    components = [{"type": "body", "parameters": [{"type": "text", "text": "ORD-1"}]}]
    assert (
        make_client(rec).send_template("919800000001", "order_waiting", "en", components)
        == "wamid.OUT1"
    )
    [request] = rec.requests
    assert str(request.url) == MESSAGES_URL
    assert request.headers["Authorization"] == "Bearer test-token"
    assert json.loads(request.content) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "919800000001",
        "type": "template",
        "template": {"name": "order_waiting", "language": {"code": "en"}, "components": components},
    }


def test_send_buttons_truncates_and_limits() -> None:
    rec = Recorder()
    buttons = [
        Button(id="o:a", title="Haan, sab sahi hai!!"),
        Button(id="o:b", title="Haan, sab sahi hai!!"),
        Button(id="o:c", title="Cancel"),
        Button(id="o:d", title="Fourth"),
    ]
    make_client(rec).send(outbound("Order summary", buttons))
    [body] = rec.json_bodies()
    assert body["type"] == "interactive"
    sent = body["interactive"]["action"]["buttons"]
    assert len(sent) == 3
    titles = [b["reply"]["title"] for b in sent]
    assert len(set(titles)) == 3 and all(len(t) <= 20 for t in titles)
    assert [b["reply"]["id"] for b in sent] == ["o:a", "o:b", "o:c"]
    assert body["interactive"]["body"]["text"] == "Order summary"


def test_long_body_is_sent_as_text_first() -> None:
    rec = Recorder()
    long_text = "\n".join(f"line {i} Parle-G 70 g x 5 peti" for i in range(80))
    make_client(rec).send(outbound(long_text, [Button(id="o:a", title="Haan")]))
    first, second = rec.json_bodies()
    assert first["type"] == "text" and first["text"]["body"] == long_text
    assert second["type"] == "interactive"
    assert len(second["interactive"]["body"]["text"]) <= 1024


def test_send_audio_uploads_then_sends_voice(tmp_path: Any) -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "MEDIA123"})
        return ok_send()

    rec = Recorder(responder)
    audio = tmp_path / "reply.ogg"
    audio.write_bytes(b"OggS-fake")
    msg = outbound().model_copy(update={"audio_path": str(audio)})
    make_client(rec).send(msg)
    text_req, upload_req, audio_req = rec.requests
    assert upload_req.url.path.endswith(f"{PHONE_ID}/media")
    assert b"OggS-fake" in upload_req.content
    assert json.loads(audio_req.content)["audio"] == {"id": "MEDIA123", "voice": True}
    assert json.loads(text_req.content)["type"] == "text"


def test_download_media_two_steps_with_bearer() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.host == "graph.facebook.com":
            return httpx.Response(
                200, json={"url": "https://lookaside.fbsbx.com/m/1", "mime_type": "audio/ogg"}
            )
        return httpx.Response(200, content=b"voice-bytes")

    rec = Recorder(responder)
    data, mime = make_client(rec).download_media("1203456789012345")
    assert (data, mime) == (b"voice-bytes", "audio/ogg")
    assert all(r.headers["Authorization"] == "Bearer test-token" for r in rec.requests)
    assert rec.requests[0].url.path == "/v23.0/1203456789012345"


def test_download_media_refreshes_expired_url() -> None:
    downloads = iter([httpx.Response(404, json={}), httpx.Response(200, content=b"ok")])

    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.host == "graph.facebook.com":
            return httpx.Response(200, json={"url": "https://lookaside.fbsbx.com/m/1"})
        return next(downloads)

    rec = Recorder(responder)
    data, _ = make_client(rec).download_media("42")
    assert data == b"ok"
    assert len(rec.requests) == 4  # meta, 404, fresh meta, download


def test_mark_read_with_typing_indicator() -> None:
    rec = Recorder(lambda _: httpx.Response(200, json={"success": True}))
    make_client(rec).mark_read("wamid.IN1", typing=True)
    [body] = rec.json_bodies()
    assert body["status"] == "read" and body["message_id"] == "wamid.IN1"
    assert body["typing_indicator"] == {"type": "text"}


def test_retries_server_errors_with_backoff() -> None:
    responses = iter([httpx.Response(500), meta_error(429, 130429), ok_send("wamid.OK")])
    rec = Recorder(lambda _: next(responses))
    sleeps: list[float] = []
    assert make_client(rec, sleeps).send_text("9198", "hi") == "wamid.OK"
    assert sleeps == [0.5, 1.0]


def test_retries_network_errors() -> None:
    calls = {"n": 0}

    def responder(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("boom", request=request)
        return ok_send()

    assert make_client(Recorder(responder)).send_text("9198", "hi") == "wamid.OUT1"


def test_gives_up_after_max_retries() -> None:
    rec = Recorder(lambda _: httpx.Response(503))
    with pytest.raises(WhatsAppError) as info:
        make_client(rec).send_text("9198", "hi")
    assert info.value.status_code == 503
    assert len(rec.requests) == 4


def test_recipient_not_allowed_is_clear_and_not_retried() -> None:
    rec = Recorder(lambda _: meta_error(400, 131030, "Recipient phone number not in allowed list"))
    with pytest.raises(RecipientNotAllowedError, match="131030"):
        make_client(rec).send_text("9198", "hi")
    assert len(rec.requests) == 1


def test_outside_24h_window_error() -> None:
    rec = Recorder(lambda _: meta_error(400, 131047, "Re-engagement message"))
    with pytest.raises(OutsideWindowError, match="24-hour"):
        make_client(rec).send_text("9198", "hi")


def test_other_client_errors_raise_without_retry() -> None:
    rec = Recorder(lambda _: meta_error(401, 190, "Invalid OAuth access token"))
    with pytest.raises(WhatsAppError, match="190"):
        make_client(rec).send_text("9198", "hi")
    assert len(rec.requests) == 1


def test_from_settings_requires_configuration() -> None:
    from thokdesk.config import Settings

    assert WhatsAppClient.from_settings(Settings(_env_file=None)) is None
    configured = Settings(_env_file=None, whatsapp_access_token="t", whatsapp_phone_number_id="1")
    assert isinstance(WhatsAppClient.from_settings(configured), WhatsAppClient)


def test_helpers() -> None:
    assert split_text("short", 10) == ["short"]
    chunks = split_text("aaaa\nbbbb\ncccc\n" + "d" * 25, 10)
    assert all(len(c) <= 10 for c in chunks) and "".join(chunks).count("d") == 25
    assert button_titles(["A" * 30, "A" * 30]) == ["A" * 19 + "…", "A" * 18 + " 2"]


def test_health_summarizes_entities_and_checks_subscribed_app_pages() -> None:
    waba_id = "waba-test"
    issue = {
        "entity_type": "BUSINESS",
        "errors": [
            {
                "error_code": 141010,
                "error_description": "Business verification required",
                "possible_solution": "Verify the business",
            }
        ],
    }
    responses = iter(
        [
            {
                "status": "ACTIVE",
                "account_review_status": "APPROVED",
                "business_verification_status": "not_verified",
                "health_status": {"can_send_message": "LIMITED", "entities": [issue]},
            },
            {
                "status": "CONNECTED",
                "quality_rating": "GREEN",
                "health_status": {"can_send_message": "BLOCKED", "entities": [issue]},
            },
            {
                "data": [{"whatsapp_business_api_data": {"id": "other-app"}}],
                "paging": {
                    "cursors": {"after": "next-app"},
                    "next": "https://example.invalid/ignored",
                },
            },
            {"data": [{"whatsapp_business_api_data": {"id": "our-app"}}]},
        ]
    )
    rec = Recorder(lambda _: httpx.Response(200, json=next(responses)))
    assert make_client(rec).health(waba_id, "our-app") == {
        "configured": True,
        "can_send_message": "BLOCKED",
        "errors": [
            {
                "entity": "BUSINESS",
                "code": 141010,
                "description": "Business verification required",
                "solution": "Verify the business",
            }
        ],
        "app_subscribed": True,
        "waba": {
            "status": "ACTIVE",
            "account_review_status": "APPROVED",
            "business_verification_status": "not_verified",
        },
        "phone_number": {"status": "CONNECTED", "quality_rating": "GREEN"},
    }
    waba, phone, apps, next_apps = rec.requests
    assert waba.url.path == f"/v23.0/{waba_id}"
    assert waba.url.params["fields"] == (
        "status,account_review_status,business_verification_status,health_status"
    )
    assert phone.url.path == f"/v23.0/{PHONE_ID}"
    assert phone.url.params["fields"] == "status,quality_rating,health_status"
    assert apps.url.path == next_apps.url.path == f"/v23.0/{waba_id}/subscribed_apps"
    assert next_apps.url.host == "graph.facebook.com"
    assert next_apps.url.params["after"] == "next-app"
    assert all(r.method == "GET" for r in rec.requests)


def test_subscribe_posts_to_waba_and_reports_graph_errors() -> None:
    rec = Recorder(lambda _: httpx.Response(200, json={"success": True}))
    make_client(rec).subscribe("waba-test")
    [request] = rec.requests
    assert request.method == "POST"
    assert request.url.path == "/v23.0/waba-test/subscribed_apps"
    assert request.headers["Authorization"] == "Bearer test-token"
    rejected = Recorder(lambda _: meta_error(400, 100, "Invalid test-token"))
    with pytest.raises(WhatsAppError, match="code 100") as err:
        make_client(rejected).subscribe("waba-test")
    assert "test-token" not in str(err.value)


def test_send_document_uploads_then_sends_with_its_file_name(tmp_path: Any) -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/media"):
            return httpx.Response(200, json={"id": "DOC123"})
        return ok_send()

    rec = Recorder(responder)
    pdf = tmp_path / "INV-TD-1.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    msg = outbound().model_copy(update={"document_path": str(pdf), "document_name": "INV-TD-1.pdf"})
    make_client(rec).send(msg)
    _, upload_req, doc_req = rec.requests
    assert b"%PDF-1.4 fake" in upload_req.content
    assert json.loads(doc_req.content)["document"] == {"id": "DOC123", "filename": "INV-TD-1.pdf"}
