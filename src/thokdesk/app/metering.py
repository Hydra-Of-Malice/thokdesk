"""Measured model calls: which model ran for a message, for how long, and whether it worked.

The pipeline wraps every provider slot in :class:`Metered`. While a message is being handled,
each call to a provider method is timed and added to that message's call log; the pipeline then
writes one ``model_calls`` audit entry per message. ``model_stats`` turns those entries into the
figures the owner API reports: seconds from message to read-back and SIE calls per order.

No cost figure is computed: SIE's responses carry no billed units and no unit price is recorded
here, so a cost per order would be invented.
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
)


@dataclass(slots=True)
class Call:
    """One timed provider call."""

    slot: str
    model: str
    op: str
    ms: float
    ok: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "slot": self.slot,
            "model": self.model,
            "op": self.op,
            "ms": round(self.ms, 1),
            "ok": self.ok,
        }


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
            try:
                result = value(*args, **kwargs)
                ok = True
                return result
            finally:
                model = str(getattr(self._inner, "name", type(self._inner).__name__))
                log.calls.append(
                    Call(self._slot, model, name, (self._timer() - started) * 1000, ok)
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
    entries: Iterable[dict[str, Any]], *, since: datetime | None = None
) -> dict[str, Any]:
    """Figures from ``model_calls`` audit entries (optionally only those at or after ``since``).

    * ``readback_seconds``: time the desk spent from taking a message to releasing its
      read-back, median and 95th percentile, over ``n`` messages whose reply was a read-back.
    * ``sie_calls_per_order``: SIE model calls summed over every message of an order, median
      over ``n`` orders.
    * ``by_model``: calls and median milliseconds per model.
    """
    readback: list[float] = []
    sie_per_order: defaultdict[str, int] = defaultdict(int)
    per_model: defaultdict[str, list[float]] = defaultdict(list)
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
            if order_id and model.startswith("sie:"):
                sie_per_order[order_id] += 1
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
        "by_model": {
            model: {"calls": len(ms), "median_ms": round(median(ms), 1)}
            for model, ms in sorted(per_model.items())
        },
        "failed_calls": failed,
        "cost_per_order": None,
    }


__all__ = ["ACTIVE", "EVENT", "Call", "CallLog", "Metered", "meter", "model_stats"]
