"""Measured model calls: which model ran for a message, for how long, and whether it worked.

The pipeline wraps every provider slot in :class:`Metered`. While a message is being handled,
each call to a provider method is timed and added to that message's call log; the pipeline then
writes one ``model_calls`` audit entry per message. ``model_stats`` turns those entries into the
figures the owner API reports: seconds from message to read-back and SIE calls per order.

Each call also records the SIE credits charged for it, as SIE reports them in every response
(``providers.credits``), so ``model_stats`` can give measured credits per order. A cost in
dollars is reported only from operator-set ``MODEL_PRICES``.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import median
from typing import Any

from thokdesk.providers.base import ProviderSet
from thokdesk.providers.credits import tally

EVENT = "model_calls"
SLOTS = (
    "stt_primary",
    "stt_crosscheck",
    "image_reader",
    "pdf_reader",
    "extractor_llm",
    "embedder",
    "reranker",
    "narrator_llm",
    "guard",
    "transliterator",
    "tts",
    "intent_classifier",
    "pii_finder",
)


@dataclass(slots=True)
class Call:
    """One timed provider call."""

    slot: str
    model: str
    op: str
    ms: float
    ok: bool
    credits: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "slot": self.slot,
            "model": self.model,
            "op": self.op,
            "ms": round(self.ms, 1),
            "ok": self.ok,
        }
        if self.credits:
            entry["credits"] = round(self.credits, 6)
        return entry


class CallLog:
    """The calls made while one message is handled (a context variable holds the active one)."""

    def __init__(self) -> None:
        self.calls: list[Call] = []


ACTIVE: ContextVar[CallLog | None] = ContextVar("model_call_log", default=None)


class Metered:
    """Wraps one provider: public methods are timed into the active :class:`CallLog`.

    ``__class__`` reports the wrapped provider's class, so ``isinstance`` checks elsewhere
    (``intake`` asks whether the PDF reader is the local text-layer reader) still hold.
    Attribute reads (``name``, ``calls`` on the fakes) pass through unchanged.
    """

    def __init__(
        self, slot: str, inner: Any, timer: Callable[[], float] = time.perf_counter
    ) -> None:
        object.__setattr__(self, "_slot", slot)
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_timer", timer)

    @property  # type: ignore[misc]
    def __class__(self) -> type:
        return type(self._inner)

    def __getattr__(self, name: str) -> Any:
        value = getattr(self._inner, name)
        if name.startswith("_") or not callable(value):
            return value

        def timed(*args: Any, **kwargs: Any) -> Any:
            log = ACTIVE.get()
            if log is None:
                return value(*args, **kwargs)
            started = self._timer()
            ok = False
            charged: list[float] = []
            try:
                with tally() as charged:
                    result = value(*args, **kwargs)
                ok = True
                return result
            finally:
                model = str(getattr(self._inner, "name", type(self._inner).__name__))
                log.calls.append(
                    Call(
                        self._slot,
                        model,
                        name,
                        (self._timer() - started) * 1000,
                        ok,
                        sum(charged),
                    )
                )

        return timed

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._inner, name, value)


def meter(providers: ProviderSet, timer: Callable[[], float] = time.perf_counter) -> ProviderSet:
    """``providers`` with every configured slot wrapped in :class:`Metered` (a missing set,
    as some unit tests pass, stays missing)."""
    if providers is None:
        return providers
    update = {
        slot: Metered(slot, inner, timer)
        for slot in SLOTS
        if (inner := getattr(providers, slot)) is not None and not isinstance(inner, Metered)
    }
    return providers.model_copy(update=update)


def _percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile of a non-empty list."""
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * q // 1))  # ceil(n * q), at least 1
    return ordered[int(rank) - 1]


def model_stats(
    entries: Iterable[dict[str, Any]],
    *,
    since: datetime | None = None,
    prices: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Figures from ``model_calls`` audit entries (optionally only those at or after ``since``).

    * ``readback_seconds``: time the desk spent from taking a message to releasing its
      read-back, median and 95th percentile, over ``n`` messages whose reply was a read-back.
    * ``sie_calls_per_order``: SIE model calls summed over every message of an order, median
      over ``n`` orders.
    * ``by_model``: calls and median milliseconds per model.
    * ``sie_credits_per_order``: SIE credits charged over every message of an order, as SIE
      reported them, median and 90th percentile over ``n`` orders; ``total`` over all messages.
    * ``cost_per_order``: median per-order cost estimate when ``prices`` is provided, else
      ``None``.  Prices are US dollars per call; only models with a configured price
      contribute to the estimate.
    """
    readback: list[float] = []
    # calls_per_order[order_id][model] = call count
    calls_per_order: defaultdict[str, defaultdict[str, int]] = defaultdict(lambda: defaultdict(int))
    per_model: defaultdict[str, list[float]] = defaultdict(list)
    credits_by_model: defaultdict[str, float] = defaultdict(float)
    credits_per_order: defaultdict[str, float] = defaultdict(float)
    credits_total = 0.0
    failed = 0
    for entry in entries:
        at = entry.get("created_at")
        if isinstance(at, str):
            at = datetime.fromisoformat(at)
        if isinstance(at, datetime) and at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        if since is not None and isinstance(at, datetime) and at < since:
            continue
        payload = entry.get("payload") or {}
        calls = payload.get("calls") or []
        if payload.get("first_reply") == "readback" and payload.get("handle_ms") is not None:
            readback.append(float(payload["handle_ms"]) / 1000)
        order_id = entry.get("order_id")
        for call in calls:
            model = str(call.get("model", "?"))
            per_model[model].append(float(call.get("ms", 0.0)))
            failed += 0 if call.get("ok", True) else 1
            charged = float(call.get("credits") or 0.0)
            credits_by_model[model] += charged
            credits_total += charged
            if order_id:
                calls_per_order[order_id][model] += 1
                credits_per_order[order_id] += charged

    # Preserve the existing sie_calls_per_order output by summing SIE-prefixed models.
    sie_per_order: dict[str, int] = {
        oid: sum(c for m, c in models.items() if m.startswith("sie:"))
        for oid, models in calls_per_order.items()
        if any(m.startswith("sie:") for m in models)
    }

    # Cost estimate: only when at least one price is configured.
    cost_per_order: dict[str, Any] | None = None
    if prices:
        priced_models = sorted(m for m in per_model if m in prices)
        unpriced_models = sorted(m for m in per_model if m not in prices)
        order_costs: list[float] = []
        for _oid, model_counts in calls_per_order.items():
            order_sum = sum(prices[m] * cnt for m, cnt in model_counts.items() if m in prices)
            if order_sum > 0:
                order_costs.append(order_sum)
        if order_costs:
            cost_per_order = {
                "estimate_usd": round(median(order_costs), 4),
                "basis": "per-call prices from MODEL_PRICES",
                "priced_models": priced_models,
                "unpriced_models": unpriced_models,
                "orders": len(order_costs),
            }

    return {
        "readback_seconds": {
            "n": len(readback),
            "median": round(median(readback), 2) if readback else None,
            "p95": round(_percentile(readback, 0.95), 2) if readback else None,
        },
        "sie_calls_per_order": {
            "n": len(sie_per_order),
            "median": median(sie_per_order.values()) if sie_per_order else None,
        },
        "sie_credits_per_order": {
            "n": len(order_credits := [c for c in credits_per_order.values() if c > 0]),
            "median": round(median(order_credits), 2) if order_credits else None,
            "p90": round(_percentile(order_credits, 0.9), 2) if order_credits else None,
            "total": round(credits_total, 2),
        },
        "by_model": {
            model: {
                "calls": len(ms),
                "median_ms": round(median(ms), 1),
                "credits": round(credits_by_model[model], 2),
            }
            for model, ms in sorted(per_model.items())
        },
        "failed_calls": failed,
        "cost_per_order": cost_per_order,
    }


__all__ = ["ACTIVE", "EVENT", "Call", "CallLog", "Metered", "meter", "model_stats"]
