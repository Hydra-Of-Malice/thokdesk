"""Everything one running ThokDesk process holds: world, store, providers, channels, worker."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from thokdesk.app.demo_menu import DemoMenu
from thokdesk.app.followups import PaymentFollowups
from thokdesk.app.guests import GuestDesk
from thokdesk.app.lazy import mod
from thokdesk.app.master_data import MasterData
from thokdesk.app.observability import safe_for_log
from thokdesk.app.outbox import Outbox
from thokdesk.app.owner_settings import OwnerSettings
from thokdesk.app.pipeline import Pipeline, hash_id
from thokdesk.app.worker import Job, SenderSerialWorker
from thokdesk.channels.twilio_client import TwilioClient
from thokdesk.channels.webchat import WebChatChannel
from thokdesk.channels.whatsapp import (
    COUNTED_DELIVERY_STATUSES,
    DeliveryFailure,
    WhatsAppClient,
    WhatsAppError,
)
from thokdesk.config import Settings
from thokdesk.domain.orders import Order
from thokdesk.domain.world import World
from thokdesk.graph import MemoryGraph, Neo4jGraph, PurchaseGraph, resync, upsert_approved_order
from thokdesk.graph.base import Snapshot
from thokdesk.providers.base import ProviderSet

log = logging.getLogger(__name__)
DELIVERY_FAILURE_EVENT = "delivery_status_failed"

READBACK_TIMEOUT = timedelta(hours=12)
"""How long an order may wait for the shop (an answer, or the read-back confirmation) before it
expires and its stock is released."""
SWEEP_INTERVAL = timedelta(minutes=5)
"""The expiry sweep runs at most this often, before handling a message."""


class Runtime:
    """The live objects behind the web app. Built once per process by :func:`build_runtime`."""

    def __init__(
        self,
        settings: Settings,
        store: Any,
        pipeline: Pipeline,
        webchat: WebChatChannel,
        whatsapp: WhatsAppClient | TwilioClient | None = None,
        *,
        max_workers: int = 8,
        readback_timeout: timedelta = READBACK_TIMEOUT,
        sweep_interval: timedelta = SWEEP_INTERVAL,
    ) -> None:
        self.settings = settings
        self.store = store
        self.pipeline = pipeline
        self.owner_settings = OwnerSettings(pipeline, store)
        self.webchat = webchat
        self.whatsapp = whatsapp
        self.worker = SenderSerialWorker(self.process, max_workers=max_workers)
        self.master = MasterData(pipeline, store, owner_wa_id=settings.owner_wa_id)
        self.guests = GuestDesk(self.master, store, settings, now=pipeline.now)
        pipeline.guests = self.guests
        pipeline.menu = DemoMenu(settings, now=pipeline.now, store=store)
        self.followups = PaymentFollowups(pipeline, store, settings)
        self.failures: deque[DeliveryFailure] = deque(maxlen=20)
        self.delivery_statuses = dict.fromkeys(COUNTED_DELIVERY_STATUSES, 0)
        self.warmup_error: str | None = None
        self.ready = False
        self.readback_timeout = readback_timeout
        self.sweep_interval = sweep_interval
        self._last_sweep: float | None = None  # time.monotonic() of the last sweep
        self._sweep_lock = threading.Lock()
        self._graph: PurchaseGraph | None = None
        self._graph_lock = threading.Lock()
        pipeline.on_order_approved = self.sync_approved_order

    @property
    def graph(self) -> PurchaseGraph:
        """Lazily initialize the graph from the seed world and stored approvals."""
        with self._graph_lock:
            if self._graph is None:
                self._initialize_graph()
            return self._graph

    def resync_graph(self) -> Snapshot:
        """Refresh the graph from the source data, serializing with approval updates."""
        with self._graph_lock:
            if self._graph is None:
                return self._initialize_graph()
            return resync(self._graph, self.world, self.store)

    def sync_approved_order(self, order: Order) -> None:
        """Index a newly stored approval, or include it in the first sync."""
        with self._graph_lock:
            if self._graph is None:
                self._initialize_graph()
            else:
                upsert_approved_order(self._graph, self.world, self.store, order)

    def close_graph(self) -> None:
        """Release the graph's resources if it was initialized."""
        with self._graph_lock:
            if self._graph is not None:
                self._graph.close()
                self._graph = None

    def _initialize_graph(self) -> Snapshot:
        settings = self.settings
        graph: PurchaseGraph
        if settings.neo4j_uri:
            graph = Neo4jGraph(
                settings.neo4j_uri,
                user=settings.neo4j_user,
                password=settings.neo4j_password,
                database=settings.neo4j_database,
            )
        else:
            graph = MemoryGraph()
        try:
            snapshot = resync(graph, self.world, self.store)
        except Exception:
            graph.close()
            raise
        self._graph = graph
        return snapshot

    @property
    def world(self) -> World:
        """The current reference data with saved owner overrides applied."""
        return self.pipeline.world

    @property
    def owner_id(self) -> str:
        """The owner's id (WhatsApp number, or ``"owner"`` in the web chat)."""
        return self.pipeline.owner_id

    def warm(self) -> None:
        """Build heavy components (catalogue index, engine, gate). Runs off the event loop."""
        try:
            self.pipeline.prepare()
            self.ready = True
        except Exception as exc:
            self.warmup_error = f"{type(exc).__name__}: {exc}"
            log.exception("warm-up failed; messages will get the fallback reply until fixed")

    def sweep(self, *, force: bool = False) -> list[str]:
        """Expire orders the shop left waiting for ``readback_timeout`` and release their stock
        (``orders.Store.expire_stale``, audited there). Runs at most once per
        ``sweep_interval`` unless ``force``, never twice at once, and never raises: a failed
        sweep is logged and tried again on the next cadence. Then runs the day's payment
        follow-ups if they are switched on. Returns the expired order ids."""
        now = time.monotonic()
        interval = self.sweep_interval.total_seconds()
        due = self._last_sweep is None or now - self._last_sweep >= interval
        if not (force or due) or not self._sweep_lock.acquire(blocking=False):
            return []
        try:
            self._last_sweep = now
            expired: list[str] = self.store.expire_stale(
                now=self.pipeline.now(), older_than=self.readback_timeout
            )
        except Exception:
            log.exception("expiry sweep failed")
            return []
        finally:
            self._sweep_lock.release()
        if expired:
            log.info("expired %d unanswered order(s): %s", len(expired), ", ".join(expired))
        self._purge_guests()
        self._daily_followups()
        return expired

    def _purge_guests(self) -> None:
        """Remove guest demo numbers past ``GUEST_TTL_HOURS``. A failure is logged and retried
        on the next sweep."""
        try:
            removed = self.guests.purge_expired()
        except Exception:
            log.exception("guest purge failed")
            return
        if removed:
            log.info("removed %d expired guest demo number(s)", removed)

    def _daily_followups(self) -> None:
        """With ``PAYMENT_REMINDERS_AUTO``, send the day's payment follow-ups once (India time).
        A failure is logged and retried on the next sweep."""
        if not self.settings.payment_reminders_auto:
            return
        try:
            counts = self.followups.run_daily()
        except Exception:
            log.exception("scheduled payment follow-ups failed")
            return
        if counts is not None:
            log.info("daily payment follow-ups: %s", counts)

    def replay_inbox(self) -> int:
        """Queue every message the webhook acknowledged but a previous process did not finish
        (the durable inbox). Call once the worker has started. Returns how many were queued."""
        try:
            pending = self.store.pending_inbound()
        except Exception:
            log.exception("could not read the inbox; nothing replayed")
            return 0
        for message in pending:
            self.worker.submit(
                Job(key=message.sender_id, message=message, already_claimed=True, durable=True)
            )
        if pending:
            log.warning("replaying %d unfinished inbound message(s)", len(pending))
        return len(pending)

    def process(self, job: Job) -> None:
        """Worker entry point (thread pool): run :meth:`_process`, then settle the message in
        the durable inbox (done, or one more failed attempt)."""
        if not job.durable:
            self._process(job)
            return
        error: str | None = None
        try:
            self._process(job)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            try:
                self.store.finish_inbound(job.message.message_id, error=error)
            except Exception:
                log.exception("could not settle inbox entry %s", job.message.message_id)

    def _process(self, job: Job) -> None:
        """Expire stale orders on a cadence, download WhatsApp media, then run the pipeline."""
        self.sweep()
        message, media = job.message, job.media_bytes
        if message.channel == "whatsapp" and not self.pipeline.handles_sender(
            message.sender_id, message.text
        ):
            # Shared number: leave the message unread and unanswered for the other inbox.
            self.pipeline.handle(message, None, already_claimed=job.already_claimed)
            return
        if message.channel == "whatsapp" and self.whatsapp is not None:
            try:
                self.whatsapp.mark_read(message.message_id, typing=True)
            except WhatsAppError as exc:
                log.info("mark_read failed: %s", exc)
            if media is None and message.media is not None and message.media.media_id:
                try:
                    media, mime = self.whatsapp.download_media(message.media.media_id)
                    message = message.model_copy(
                        update={"media": message.media.model_copy(update={"mime_type": mime})}
                    )
                except WhatsAppError as exc:
                    log.warning("media download failed for %s: %s", message.message_id, exc)
        self.pipeline.handle(message, media, already_claimed=job.already_claimed)

    def record_failure(self, failure: DeliveryFailure) -> None:
        """Persist a Meta failure and keep the recent dashboard history."""
        recipient = failure.recipient_id
        pattern = re.escape(recipient)
        if recipient.isascii() and recipient.isdigit():
            # Meta may include the recipient as a formatted phone number in its error text.
            pattern = r"\+?" + r"[ .()-]*".join(recipient)

        def redact(text: str) -> str:
            if recipient:
                text = re.sub(pattern, "[redacted]", text)
            for secret in (self.settings.whatsapp_access_token, self.settings.whatsapp_app_secret):
                if secret:
                    text = text.replace(secret, "[redacted]")
            return text

        title = redact(failure.title)
        payload = {
            "message_id": failure.message_id,
            "recipient_hash": hash_id(recipient) if recipient else None,
            "code": failure.code,
            "title": title,
        }
        details = redact(failure.details) if failure.details is not None else None
        href = redact(failure.href) if failure.href is not None else None
        if details is not None:
            payload["details"] = details
        if href is not None:
            payload["href"] = href
        self.store.append_audit(DELIVERY_FAILURE_EVENT, payload)
        self.failures.appendleft(replace(failure, title=title, details=details, href=href))
        log.warning(
            "WhatsApp delivery failed (code %s): %s%s",
            failure.code,
            safe_for_log(title),
            f" — {safe_for_log(details)}" if details else "",
        )


def load_world(settings: Settings) -> World:
    """Load the seed world (or generate the synthetic one if the seed directory is empty), then
    map any real demo phones from the git-ignored ``settings.demo_contacts_path`` onto it."""
    data = mod("data")
    seed = Path(settings.thokdesk_data_dir)
    if seed.is_dir() and any(seed.iterdir()):
        world = data.load_world(seed)
    else:
        log.warning("no seed data in %s; using the generated synthetic world", seed)
        world = data.generate_world()
    overrides = data.load_contact_overrides(settings.demo_contacts_path)
    if overrides:
        log.info("mapped %d demo phone number(s) onto synthetic shops", len(overrides))
    return data.apply_contact_overrides(world, overrides, owner_wa_id=settings.owner_wa_id)


def open_store(settings: Settings, world: World) -> Any:
    """Open the order store, create tables and seed stock on first run."""
    url = settings.database_url
    if url.startswith("sqlite:///") and ":memory:" not in url:
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    store = mod("orders").Store(url)
    store.create_all()
    if not store.stock_snapshot():
        store.seed_stock(world.stock)
    return store


def build_runtime(
    settings: Settings,
    *,
    world: World | None = None,
    store: Any = None,
    providers: ProviderSet | None = None,
    whatsapp: WhatsAppClient | TwilioClient | None = None,
    clock: Callable[[], datetime] | None = None,
) -> Runtime:
    """Wire a runtime from settings; any piece can be injected (tests, the CLI demo)."""
    world = world or load_world(settings)
    store = store if store is not None else open_store(settings, world)
    store.initialize_ledger(world.invoices, world.customers, world.catalogue, world.today)
    if providers is None:
        arm = "fake" if settings.thokdesk_provider_mode == "fake" else "default"
        providers = mod("providers").build_providers(settings, arm=arm)
    channel: WhatsAppClient | TwilioClient | None = whatsapp
    if settings.whatsapp_provider == "twilio":
        if channel is None:
            channel = TwilioClient.from_settings(settings, store=store, option_ttl=READBACK_TIMEOUT)
        log.info("Twilio sandbox selected. Owner approval template alerts are disabled.")
    elif channel is None:
        channel = WhatsAppClient.from_settings(settings)
    webchat = WebChatChannel()
    outbox = Outbox(webchat, channel, settings=settings, store=store)
    pipeline = Pipeline(world, store, providers, settings, outbox=outbox, clock=clock)
    runtime = Runtime(settings, store, pipeline, webchat, channel)
    applied = runtime.master.apply_overlay()
    if applied:
        log.info("applied %d owner master-data record(s) over the seed", applied)
    runtime._purge_guests()
    return runtime
