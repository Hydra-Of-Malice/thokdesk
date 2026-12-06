"""Durable intake: webhook messages survive a restart; the sweeper and ops metrics."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.app.support import APP_SECRET, WebClient, sign_body, webhook_payload
from thokdesk.app.main import _sweep_forever, create_app
from thokdesk.app.runtime import Runtime
from thokdesk.app.worker import Job
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import InboundMessage


def _post(client: WebClient, sender: str, text: str, wamid: str) -> None:
    body = webhook_payload(sender, text, wamid)
    headers = {
        "X-Hub-Signature-256": sign_body(body, APP_SECRET),
        "Content-Type": "application/json",
    }
    assert client.post("/webhook/whatsapp", content=body, headers=headers).status_code == 200


def test_a_webhook_message_is_settled_in_the_inbox(client: WebClient, runtime: Runtime) -> None:
    _post(client, "919800000001", "2 peti parle", "wamid.D1")
    assert runtime.worker.wait_idle(10)
    assert runtime.store.inbox_counts()["done"] == 1
    assert runtime.store.pending_inbound() == []


def test_unfinished_messages_are_replayed_at_startup(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    message = InboundMessage(
        message_id="wamid.CRASHED",
        sender_id="919800000001",
        received_at=datetime.now(UTC),
        kind=InputKind.TEXT,
        text="2 peti parle",
    )
    assert runtime.store.enqueue_inbound(message)  # acknowledged, then the process died
    handled: list[tuple[str, bool]] = []

    def handle(msg: Any, media: Any = None, *, already_claimed: bool = False) -> list[Any]:
        handled.append((msg.message_id, already_claimed))
        return []

    monkeypatch.setattr(runtime.pipeline, "handle", handle)
    with WebClient(create_app(runtime.settings, runtime=runtime)):
        assert runtime.worker.wait_idle(10)
    assert handled == [("wamid.CRASHED", True)]
    assert runtime.store.inbox_counts() == {"pending": 0, "done": 1, "failed": 0}


def test_a_failing_job_counts_an_attempt(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    message = InboundMessage(
        message_id="wamid.BOOM",
        sender_id="919800000002",
        received_at=datetime.now(UTC),
        kind=InputKind.TEXT,
        text="x",
    )
    runtime.store.enqueue_inbound(message)

    def boom(*_: Any, **__: Any) -> list[Any]:
        raise RuntimeError("boom")

    monkeypatch.setattr(runtime.pipeline, "handle", boom)
    with pytest.raises(RuntimeError):
        runtime.process(Job(key="x", message=message, already_claimed=True, durable=True))
    assert [m.message_id for m in runtime.store.pending_inbound()] == ["wamid.BOOM"]


async def test_the_sweeper_runs_without_messages(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime.sweep_interval = timedelta(seconds=0)  # clamped to one second
    calls: list[bool] = []
    monkeypatch.setattr(runtime, "sweep", lambda **_: calls.append(True) or [])
    task = asyncio.create_task(_sweep_forever(runtime))
    await asyncio.sleep(1.3)
    task.cancel()
    assert calls


def test_ops_metrics(client: WebClient, runtime: Runtime) -> None:
    _post(client, "919800000001", "2 peti parle", "wamid.M1")
    assert runtime.worker.wait_idle(10)
    body = client.get("/ops/metrics").json()
    assert body["inbox"]["done"] == 1
    assert body["audit_chain_ok"] is True
    assert body["worker"]["pending"] == 0
    assert body["orders"]["total"] == sum(body["orders"]["by_status"].values())
    assert (
        client.get("/ops/metrics", params={"verify_chain": "false"}).json()["audit_chain_ok"]
        is None
    )
