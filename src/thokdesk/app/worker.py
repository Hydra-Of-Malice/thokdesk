"""In-process background worker with per-sender serial processing.

The webhook acknowledges Meta at once and hands the message to this worker. Messages from one
sender run strictly in arrival order (so "2 packet Maggi" and "nahi, 3 kar do" never race),
while different senders run in parallel on a thread pool, because the pipeline is synchronous.

Each sender gets a FIFO and a drain task only while it has work, so idle senders cost nothing.
All queue bookkeeping happens on the event-loop thread; only the handler runs in the pool.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from thokdesk.domain.messages import InboundMessage

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Job:
    """One inbound message waiting to be processed."""

    key: str  # serialisation key: the sender id
    message: InboundMessage
    media_bytes: bytes | None = None
    already_claimed: bool = False  # the webhook already claimed the message id in the store
    durable: bool = False  # kept in the store's inbox until processed (replayed after a crash)


class SenderSerialWorker:
    """Runs ``handler(job)`` serially per ``job.key`` and concurrently across keys."""

    def __init__(self, handler: Callable[[Job], object], *, max_workers: int = 8) -> None:
        self._handler = handler
        self._max_workers = max_workers
        self._queues: dict[str, deque[Job]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._executor: ThreadPoolExecutor | None = None
        self._pending = 0
        self._idle = threading.Condition()

    @property
    def started(self) -> bool:
        """True between :meth:`start` and :meth:`stop`."""
        return self._loop is not None

    @property
    def pending(self) -> int:
        """Jobs submitted but not yet finished."""
        with self._idle:
            return self._pending

    async def start(self) -> None:
        """Bind to the running event loop and create the thread pool."""
        self._loop = asyncio.get_running_loop()
        self._executor = ThreadPoolExecutor(self._max_workers, thread_name_prefix="thokdesk")

    async def stop(self, timeout: float = 10.0) -> None:
        """Let queued work finish (up to ``timeout`` seconds), then shut the pool down."""
        if self._tasks:
            await asyncio.wait(set(self._tasks), timeout=timeout)
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
        self._loop = None
        self._executor = None

    def submit(self, job: Job) -> None:
        """Queue ``job``. Must be called on the event-loop thread (e.g. from an async route)."""
        if self._loop is None:
            raise RuntimeError("worker is not started")
        with self._idle:
            self._pending += 1
        queue = self._queues.get(job.key)
        if queue is None:
            queue = self._queues[job.key] = deque()
            task = self._loop.create_task(self._drain(job.key, queue))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        queue.append(job)

    def submit_threadsafe(self, job: Job) -> None:
        """Queue ``job`` from any thread."""
        if self._loop is None:
            raise RuntimeError("worker is not started")
        self._loop.call_soon_threadsafe(self.submit, job)

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Block the calling (non-loop) thread until no job is pending. False on timeout."""
        with self._idle:
            return self._idle.wait_for(lambda: self._pending == 0, timeout)

    async def _drain(self, key: str, queue: deque[Job]) -> None:
        loop = asyncio.get_running_loop()
        while queue:
            job = queue.popleft()
            await loop.run_in_executor(self._executor, self._run, job)
        del self._queues[key]

    def _run(self, job: Job) -> None:
        try:
            self._handler(job)
        except Exception:
            log.exception("job for message %s failed", job.message.message_id)
        finally:
            with self._idle:
                self._pending -= 1
                self._idle.notify_all()
