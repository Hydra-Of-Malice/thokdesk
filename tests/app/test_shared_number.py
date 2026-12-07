"""THOKDESK_SHARED_NUMBER: when the WhatsApp number also feeds another inbox (a CRM subscribed to
the same WABA), ThokDesk answers only the owner and registered customers, and leaves everyone
else unread and unanswered."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.app.support import WebClient, inbound, sign_body, webhook_payload
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.app.worker import Job
from thokdesk.config import Settings
from thokdesk.domain.enums import ReasonCode, SenderTier
from thokdesk.domain.world import World


class RecordingClient:
    """Stands in for the Meta client and records which messages were marked read."""

    def __init__(self) -> None:
        self.read: list[str] = []

    def mark_read(self, message_id: str, *, typing: bool = False) -> None:
        self.read.append(message_id)

    def __getattr__(self, name: str) -> object:
        raise AttributeError(name)


@pytest.fixture
def shared(settings: Settings, world: World) -> Iterator[Runtime]:
    rt = build_runtime(
        settings.model_copy(update={"thokdesk_shared_number": True}), world=world, whatsapp=None
    )
    yield rt
    rt.store.close()


def registered(rt: Runtime) -> str:
    return next(
        c.wa_id
        for c in rt.world.customers
        if c.wa_id and c.sender_tier not in (SenderTier.UNKNOWN, SenderTier.BLOCKED)
    )


def test_unregistered_whatsapp_sender_is_ignored(shared: Runtime) -> None:
    message = inbound("919000000001", "course ki fees kitni hai?", channel="whatsapp")
    assert shared.pipeline.handle(message) == []
    assert shared.store.list_orders() == []


def test_unknown_tier_customer_is_ignored(shared: Runtime) -> None:
    unknown = shared.world.customer("C029")
    assert shared.pipeline.handle(inbound(unknown.wa_id, "5 peti", channel="whatsapp")) == []


def test_registered_customer_is_still_served(shared: Runtime) -> None:
    assert shared.pipeline.handle(inbound(registered(shared), "Parle-G 5 peti", channel="whatsapp"))


def test_web_chat_keeps_the_unknown_sender_notice(shared: Runtime) -> None:
    results = shared.pipeline.handle(inbound("919000000002", "hello"))
    assert [r.message.reason_codes for r in results if r.released] == [[ReasonCode.UNKNOWN_SENDER]]


def test_default_settings_keep_the_existing_behaviour(runtime: Runtime) -> None:
    results = runtime.pipeline.handle(inbound("919000000003", "hello", channel="whatsapp"))
    assert [r.message.reason_codes for r in results if r.released] == [[ReasonCode.UNKNOWN_SENDER]]


def test_ignored_messages_are_not_marked_read(shared: Runtime) -> None:
    client = RecordingClient()
    shared.whatsapp = client  # type: ignore[assignment]
    stranger = inbound("919000000004", "hi", channel="whatsapp")
    shared._process(Job(key=stranger.sender_id, message=stranger, already_claimed=False))
    assert client.read == []


def test_a_crash_does_not_send_the_fallback_notice_to_a_stranger(
    shared: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_: object) -> object:
        raise RuntimeError("boom")

    monkeypatch.setattr(shared.pipeline, "_route", boom)
    stranger = inbound("919000000005", "hi", channel="whatsapp")
    assert shared.pipeline.handle(stranger) == []


def test_a_signed_webhook_from_a_stranger_is_audited_and_unanswered(
    settings: Settings, world: World
) -> None:
    rt = build_runtime(
        settings.model_copy(update={"thokdesk_shared_number": True}), world=world, whatsapp=None
    )
    try:
        body = webhook_payload("919000000006", "admission kab hai?", "wamid.SHARED1")
        with WebClient(create_app(rt.settings, runtime=rt)) as web:
            response = web.post(
                "/webhook/whatsapp",
                content=body,
                headers={"X-Hub-Signature-256": sign_body(body)},
            )
            assert response.status_code == 200
            assert rt.worker.wait_idle(10)
        events = [row["event"] for row in rt.store.audit_log()]
        assert "shared_number_skip" in events
        assert "unknown_sender" not in events
        assert not any(event.startswith("outbound") for event in events)
        assert rt.store.list_orders() == []
    finally:
        rt.store.close()
