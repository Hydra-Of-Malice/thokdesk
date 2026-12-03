"""The per-sender serial worker: order within a sender, parallelism across senders."""

from __future__ import annotations

import asyncio
import threading
import time
from datetime import UTC, datetime

import pytest

from thokdesk.app.worker import Job, SenderSerialWorker
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import InboundMessage


def job(sender: str, n: int) -> Job:
    message = InboundMessage(
        message_id=f"{sender}-{n}",
        channel="webchat",
        sender_id=sender,
        received_at=datetime.now(tz=UTC),
        kind=InputKind.TEXT,
        text=str(n),
    )
    return Job(key=sender, message=message)


async def wait_idle(worker: SenderSerialWorker, timeout: float = 5.0) -> bool:
    return await asyncio.to_thread(worker.wait_idle, timeout)


async def test_one_sender_is_processed_in_arrival_order() -> None:
    seen: list[str] = []

    def handler(j: Job) -> None:
        time.sleep(0.01 if j.message.text == "0" else 0)  # the first job is the slowest
        seen.append(j.message.message_id)

    worker = SenderSerialWorker(handler, max_workers=4)
    await worker.start()
    for n in range(5):
        worker.submit(job("shop", n))
    assert await wait_idle(worker)
    await worker.stop()
    assert seen == [f"shop-{n}" for n in range(5)]


async def test_different_senders_run_in_parallel() -> None:
    barrier = threading.Barrier(2, timeout=2)
    passed: list[str] = []

    def handler(j: Job) -> None:
        barrier.wait()  # deadlocks (and times out) unless both senders run at the same time
        passed.append(j.key)

    worker = SenderSerialWorker(handler, max_workers=2)
    await worker.start()
    worker.submit(job("a", 0))
    worker.submit(job("b", 0))
    assert await wait_idle(worker)
    await worker.stop()
    assert sorted(passed) == ["a", "b"]


async def test_a_failing_job_does_not_stop_the_sender_queue() -> None:
    seen: list[int] = []

    def handler(j: Job) -> None:
        n = int(j.message.text or 0)
        if n == 1:
            raise ValueError("boom")
        seen.append(n)

    worker = SenderSerialWorker(handler)
    await worker.start()
    for n in range(3):
        worker.submit(job("shop", n))
    assert await wait_idle(worker)
    assert worker.pending == 0
    await worker.stop()
    assert seen == [0, 2]


async def test_submit_threadsafe_and_pending_count() -> None:
    release = threading.Event()
    worker = SenderSerialWorker(lambda j: release.wait(2))
    await worker.start()
    await asyncio.to_thread(worker.submit_threadsafe, job("shop", 0))
    await asyncio.sleep(0.05)
    assert worker.pending == 1
    assert not await asyncio.to_thread(worker.wait_idle, 0.05)
    release.set()
    assert await wait_idle(worker)
    await worker.stop()
    assert not worker.started


def test_submit_before_start_is_an_error() -> None:
    worker = SenderSerialWorker(lambda j: None)
    with pytest.raises(RuntimeError):
        worker.submit(job("shop", 0))
