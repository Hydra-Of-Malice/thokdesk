"""Twilio's HTTP client against httpx.MockTransport with a temporary reply-option store."""

import base64
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs

import httpx
import pytest

from tests.channels.test_whatsapp_client import Recorder, outbound
from thokdesk.channels.buttons import sign_button
from thokdesk.channels.twilio_client import TwilioClient
from thokdesk.channels.whatsapp import WhatsAppError
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import Button, InboundMessage
from thokdesk.orders import Store

ACCOUNT = "ACtest"
TOKEN = "test-twilio-token"
FROM = "whatsapp:+14155238886"
TO = "919800000001"
CALLBACK = "https://desk.example/webhook/twilio/status"
MESSAGES_URL = f"https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Messages.json"
MEDIA_URL = f"https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Messages/SMtest/Media/MEtest"


class ClientFactory(Protocol):
    """Build a Twilio client with a configurable mock HTTP response."""

    def __call__(
        self,
        respond: Callable[[httpx.Request], httpx.Response] | None = None,
        callback_url: str = CALLBACK,
    ) -> tuple[TwilioClient, Recorder]: ...


@pytest.fixture
def make_client(tmp_path: Path) -> Iterator[ClientFactory]:
    """Build a client with a recorder and its own SQLite file."""
    store = Store(f"sqlite:///{tmp_path / 'options.db'}")
    store.create_all()

    def make(
        respond: Callable[[httpx.Request], httpx.Response] | None = None,
        callback_url: str = CALLBACK,
    ) -> tuple[TwilioClient, Recorder]:
        recorder = Recorder(respond or (lambda _: httpx.Response(201, json={"sid": "SMsent"})))
        http = httpx.Client(transport=httpx.MockTransport(recorder))
        clients.append(http)
        return TwilioClient(
            ACCOUNT,
            TOKEN,
            FROM,
            store=store,
            option_ttl=timedelta(hours=12),
            status_callback_url=callback_url,
            http=http,
        ), recorder

    clients: list[httpx.Client] = []
    yield make
    for http in clients:
        http.close()
    store.close()


def test_outbound_body_is_split_and_each_request_has_auth_and_callback(
    make_client: ClientFactory,
) -> None:
    body = "न" * 1601 + "\n" + "Second line. " * 155
    client, recorder = make_client()
    assert client.send(outbound(body)) == "SMsent"
    chunks = []
    for request in recorder.requests:
        assert (request.method, str(request.url)) == ("POST", MESSAGES_URL)
        assert (
            request.headers["Authorization"]
            == "Basic " + base64.b64encode(f"{ACCOUNT}:{TOKEN}".encode()).decode()
        )
        fields = parse_qs(request.content.decode())
        chunks.append(fields.pop("Body")[0])
        assert fields == {
            "From": [FROM],
            "To": [f"whatsapp:+{TO}"],
            "StatusCallback": [CALLBACK],
        }
    assert len(chunks) > 1
    assert max(map(len, chunks)) <= 1600
    assert "".join(chunks) == body


def test_menu_keeps_every_choice_and_ambiguous_titles_require_a_number(
    make_client: ClientFactory,
) -> None:
    client, recorder = make_client(callback_url="")
    payloads = [
        sign_button(f"TD-{index}", 1, "confirm", b"button-test-secret") for index in range(4)
    ]
    buttons = [
        Button(id=payload, title=f"Choice {index}")
        for index, payload in enumerate(payloads, start=1)
    ]
    client.send(outbound("Pick a pack", buttons))
    client.send(outbound("Another pack", [buttons[-1]]))
    fields = parse_qs(recorder.requests[0].content.decode())
    assert fields["Body"] == [
        "Pick a pack\n\nReply 1 to Choice 1, 2 to Choice 2, 3 to Choice 3, 4 to Choice 4"
    ]
    assert "StatusCallback" not in fields

    message = InboundMessage(
        message_id="SMreply",
        sender_id=TO,
        kind=InputKind.TEXT,
        received_at=datetime.now(UTC),
        text="4",
    )
    selected = client.resolve_reply(message)
    assert (selected.kind, selected.button_payload) == (InputKind.BUTTON, payloads[-1])
    title = client.resolve_reply(message.model_copy(update={"text": " cHOICE 2 "}))
    assert title.button_payload == payloads[1]
    ambiguous = client.resolve_reply(message.model_copy(update={"text": "Choice 4"}))
    assert (ambiguous.kind, ambiguous.button_payload) == (InputKind.BUTTON, None)
    other_sender = message.model_copy(update={"sender_id": "919800000002"})
    assert client.resolve_reply(other_sender).kind is InputKind.TEXT


def test_bad_send_does_not_enable_its_choices(make_client: ClientFactory) -> None:
    client, _ = make_client(lambda _: httpx.Response(400, json={"code": 63016}))
    with pytest.raises(WhatsAppError, match="63016"):
        client.send(outbound("Pick a pack", [Button(id="test-id", title="Choose")]))
    reply = InboundMessage(
        message_id="SMreply",
        sender_id=TO,
        kind=InputKind.TEXT,
        received_at=datetime.now(UTC),
        text="1",
    )
    assert client.resolve_reply(reply).button_payload is None


def test_media_uses_basic_auth_only_on_twilio(make_client: ClientFactory) -> None:
    redirect = "https://cdn.example/twilio-media"

    def respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == MEDIA_URL:
            assert request.headers["Authorization"].startswith("Basic ")
            return httpx.Response(302, headers={"Location": redirect})
        assert str(request.url) == redirect
        assert "Authorization" not in request.headers
        return httpx.Response(200, content=b"audio", headers={"Content-Type": "audio/ogg"})

    client, recorder = make_client(respond)
    assert client.download_media(MEDIA_URL) == (b"audio", "audio/ogg")
    with pytest.raises(WhatsAppError, match="invalid Twilio media URL"):
        client.download_media("https://example.test/unsafe")
    assert len(recorder.requests) == 2
