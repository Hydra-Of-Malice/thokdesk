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
    assert stats["by_model"]["sie:guard"] == {"calls": 4, "median_ms": 100.0, "credits": 0.0}
    assert stats["sie_credits_per_order"] == {"n": 0, "median": None, "p90": None, "total": 0.0}
    assert stats["cost_per_order"] is None


def test_model_stats_sums_sie_credits_per_order() -> None:
    def entry(order: str, credits: list[float]) -> dict[str, Any]:
        calls = [
            {"slot": "x", "model": "sie:m", "op": "y", "ms": 10.0, "ok": True, "credits": c}
            for c in credits
        ]
        return {
            "created_at": datetime(2026, 12, 9, tzinfo=UTC),
            "order_id": order,
            "payload": {"handle_ms": 100, "first_reply": "readback", "calls": calls},
        }

    stats = model_stats([entry("A", [2.0, 1.0]), entry("A", [1.0]), entry("B", [6.0])])
    assert stats["sie_credits_per_order"] == {"n": 2, "median": 5.0, "p90": 6.0, "total": 10.0}
    assert stats["by_model"]["sie:m"]["credits"] == 10.0


def test_stats_endpoint_reports_models(client: WebClient, runtime: Runtime) -> None:
    runtime.pipeline.prepare()
    runtime.pipeline.handle(inbound("919999900024", "lifebuoy 10 wala 1 peti"))
    models = client.get("/api/v1/stats").json()["models"]
    assert models["readback_seconds"]["n"] == 1
    assert models["sie_calls_per_order"]["n"] == 0  # fake providers are not SIE
    assert models["by_model"]


# ---------------------------------------------------------------------------
# cost_per_order estimate
# ---------------------------------------------------------------------------


def _make_entry(order_id: str, models: list[str]) -> dict[str, Any]:
    """Minimal audit entry with the given models called once each."""
    calls = [{"slot": "x", "model": m, "op": "run", "ms": 10.0, "ok": True} for m in models]
    return {
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "order_id": order_id,
        "payload": {"handle_ms": 1000, "first_reply": "readback", "calls": calls},
    }


def test_cost_per_order_no_prices() -> None:
    """When no prices are configured cost_per_order stays None."""
    entries = [_make_entry("ord-1", ["fake:alpha", "fake:beta"])]
    stats = model_stats(entries)
    assert stats["cost_per_order"] is None


def test_cost_per_order_no_prices_empty_dict() -> None:
    """Passing an empty dict is equivalent to passing no prices."""
    entries = [_make_entry("ord-1", ["fake:alpha"])]
    stats = model_stats(entries, prices={})
    assert stats["cost_per_order"] is None


def test_cost_per_order_partial_prices() -> None:
    """When only some models have prices, unpriced models are listed and excluded from the
    estimate; the estimate uses only the priced model calls."""
    # ord-1: fake:alpha (priced at 0.02) + fake:beta (unpriced)  → order cost = 0.02
    # ord-2: fake:alpha (priced at 0.02) + fake:beta (unpriced)  → order cost = 0.02
    entries = [
        _make_entry("ord-1", ["fake:alpha", "fake:beta"]),
        _make_entry("ord-2", ["fake:alpha", "fake:beta"]),
    ]
    stats = model_stats(entries, prices={"fake:alpha": 0.02})
    cpo = stats["cost_per_order"]
    assert cpo is not None
    assert cpo["estimate_usd"] == round(0.02, 4)
    assert cpo["basis"] == "per-call prices from MODEL_PRICES"
    assert "fake:alpha" in cpo["priced_models"]
    assert "fake:beta" in cpo["unpriced_models"]
    assert cpo["orders"] == 2


def test_cost_per_order_full_prices_correct_median() -> None:
    """When all models are priced, estimate_usd equals the median of per-order sums.

    ord-1 uses fake:alpha once and fake:gamma once → 0.03 + 0.07 = 0.10
    ord-2 uses fake:alpha twice                    → 0.03 * 2    = 0.06
    ord-3 uses fake:gamma once                     → 0.07
    Sorted per-order costs: [0.06, 0.07, 0.10] → median = 0.07
    """
    entries = [
        _make_entry("ord-1", ["fake:alpha", "fake:gamma"]),
        _make_entry("ord-2", ["fake:alpha", "fake:alpha"]),
        _make_entry("ord-3", ["fake:gamma"]),
    ]
    prices = {"fake:alpha": 0.03, "fake:gamma": 0.07}
    stats = model_stats(entries, prices=prices)
    cpo = stats["cost_per_order"]
    assert cpo is not None
    assert cpo["estimate_usd"] == round(0.07, 4)
    assert cpo["unpriced_models"] == []
    assert cpo["orders"] == 3


def test_cost_per_order_malformed_model_prices_env() -> None:
    """MODEL_PRICES set to invalid JSON raises ValidationError at settings load time."""
    import pytest
    from pydantic import ValidationError

    from thokdesk.config import Settings

    with pytest.raises(ValidationError):
        Settings(model_prices="{bad json}")  # type: ignore[arg-type]
