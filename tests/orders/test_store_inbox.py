"""The durable inbox: claim and keep a message until processed, retry, park failures."""

from __future__ import annotations

from datetime import UTC, datetime

from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import InboundMessage
from thokdesk.orders import Store
from thokdesk.orders.store import MAX_INBOX_ATTEMPTS


def _message(message_id: str, sender: str = "919800000001") -> InboundMessage:
    return InboundMessage(
        message_id=message_id,
        sender_id=sender,
        received_at=datetime(2026, 1, 1, tzinfo=UTC),
        kind=InputKind.TEXT,
        text="2 peti parle",
    )


def test_enqueue_claims_once_and_keeps_the_message(store: Store) -> None:
    assert store.enqueue_inbound(_message("m1")) is True
    assert store.enqueue_inbound(_message("m1")) is False
    assert store.claim_message("m1") is False  # the same claim as the pipeline's
    pending = store.pending_inbound()
    assert [m.message_id for m in pending] == ["m1"]
    assert pending[0].text == "2 peti parle"
    assert store.inbox_counts() == {"pending": 1, "done": 0, "failed": 0}


def test_finished_messages_leave_the_pending_list(store: Store) -> None:
    store.enqueue_inbound(_message("m1"))
    store.enqueue_inbound(_message("m2"))
    store.finish_inbound("m1")
    assert [m.message_id for m in store.pending_inbound()] == ["m2"]
    assert store.inbox_counts() == {"pending": 1, "done": 1, "failed": 0}


def test_a_message_that_keeps_failing_is_parked(store: Store) -> None:
    store.enqueue_inbound(_message("m1"))
    for _ in range(MAX_INBOX_ATTEMPTS - 1):
        store.finish_inbound("m1", error="RuntimeError: boom")
        assert [m.message_id for m in store.pending_inbound()] == ["m1"]
    store.finish_inbound("m1", error="RuntimeError: boom")
    assert store.pending_inbound() == []
    failed = store.failed_inbound()
    assert [row["message_id"] for row in failed] == ["m1"]
    assert failed[0]["error"] == "RuntimeError: boom"


def test_finishing_an_unknown_message_is_harmless(store: Store) -> None:
    store.finish_inbound("nope")
    assert store.inbox_counts() == {"pending": 0, "done": 0, "failed": 0}


def test_hosted_postgres_urls_use_psycopg() -> None:
    from thokdesk.orders.db import normalize_database_url

    assert normalize_database_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_database_url("postgresql+psycopg://x") == "postgresql+psycopg://x"
    assert normalize_database_url("sqlite:///./a.db") == "sqlite:///./a.db"
