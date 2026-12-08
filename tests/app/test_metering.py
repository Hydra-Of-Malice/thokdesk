"""Measured model calls: each message's provider calls are timed into one audit entry, and the
owner stats report read-back latency and SIE calls per order from those entries only."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime
from typing import Any

from tests.app.support import WebClient, inbound
from thokdesk.app.metering import EVENT, Metered, meter, model_stats
from thokdesk.app.runtime import Runtime
from thokdesk.providers.fakes import fake_provider_set
from thokdesk.providers.local import PlumberPdfReader


def fixed_timer(step_s: float = 0.25) -> Any:
    """A clock that advances ``step_s`` seconds per reading."""
    ticks = itertools.count()
    return lambda: next(ticks) * step_s


def test_metered_providers_keep_their_type_and_attributes() -> None:
    providers = meter(fake_provider_set(pdf_reader=PlumberPdfReader()))
    assert isinstance(providers.pdf_reader, PlumberPdfReader)  # intake relies on this check
    assert type(providers.guard) is Metered
    assert providers.guard.name == fake_provider_set().guard.name


def test_each_message_writes_its_model_calls(runtime: Runtime) -> None:
    runtime.pipeline.prepare()  # build the catalogue index outside any message
    runtime.pipeline._timer = fixed_timer()
    results = runtime.pipeline.handle(
        inbound("919999900024", "lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti")
    )
    order_id = next(r.message.order_id for r in results if r.message.order_id)
    [entry] = runtime.store.audit_since(0, limit=None, events=[EVENT])
    payload = entry["payload"]
    assert entry["order_id"] == order_id
    assert payload["first_reply"] == "readback"
    assert payload["calls"] and all(c["ms"] == 250.0 for c in payload["calls"])
    assert {"guard", "reranker"} <= {c["slot"] for c in payload["calls"]}
    assert payload["handle_ms"] > 0


def test_a_message_without_model_calls_writes_nothing(runtime: Runtime) -> None:
    runtime.pipeline.prepare()
    message = inbound("919999900024", "lifebuoy 1 peti")
    runtime.pipeline.handle(message)
    before = runtime.store.audit_since(0, limit=None, events=[EVENT])
    assert runtime.pipeline.handle(message) == []  # a duplicate is dropped before any model
    assert runtime.store.audit_since(0, limit=None, events=[EVENT]) == before


def test_model_stats_from_entries() -> None:
    def entry(order: str, ms: float, reply: str, models: list[str]) -> dict[str, Any]:
        calls = [{"slot": "x", "model": m, "op": "y", "ms": 100.0, "ok": True} for m in models]
        payload = {"handle_ms": ms, "first_reply": reply, "calls": calls}
        return {
            "created_at": datetime(2026, 12, 9, tzinfo=UTC),
            "order_id": order,
            "payload": payload,
        }

    stats = model_stats(
        [
            entry("A", 2000, "readback", ["sie:bge-m3", "sie:guard", "sarvam:saaras"]),
            entry("A", 500, "confirmation", ["sie:guard"]),
            entry("B", 4000, "readback", ["sie:guard"]),
            entry("C", 9000, "clarification", ["sie:guard"]),
        ]
    )
    assert stats["readback_seconds"] == {"n": 2, "median": 3.0, "p95": 4.0}
    assert stats["sie_calls_per_order"] == {"n": 3, "median": 1}
    assert stats["by_model"]["sie:guard"] == {"calls": 4, "median_ms": 100.0}
    assert stats["cost_per_order"] is None


def test_stats_endpoint_reports_models(client: WebClient, runtime: Runtime) -> None:
    runtime.pipeline.prepare()
    runtime.pipeline.handle(inbound("919999900024", "lifebuoy 10 wala 1 peti"))
    models = client.get("/api/v1/stats").json()["models"]
    assert models["readback_seconds"]["n"] == 1
    assert models["sie_calls_per_order"]["n"] == 0  # fake providers are not SIE
    assert models["by_model"]
