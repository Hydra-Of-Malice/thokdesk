"""SIE credits charged per call, read from each response's ``request`` block.

Every SIE Serverless response carries ``request.credits_debited_decimal`` (and the same figure
under ``usage.credits_charged_decimal``). ``SieClient`` reports it here after each call, and
``app.metering`` opens a :func:`tally` around each metered provider call, so the audit log
holds the credits SIE itself charged, per model, per message. Nothing is estimated.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

_TALLY: ContextVar[list[float] | None] = ContextVar("sie_credit_tally", default=None)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def _one(result: Any) -> float:
    if not isinstance(result, Mapping):
        return 0.0
    request = result.get("request")
    if isinstance(request, Mapping):
        for key in ("credits_debited_decimal", "credits_debited"):
            found = _number(request.get(key))
            if found is not None:
                return found
    usage = result.get("usage")
    if isinstance(usage, Mapping):
        for key in ("credits_charged_decimal", "credits_charged"):
            found = _number(usage.get(key))
            if found is not None:
                return found
    return 0.0


def credits_in(result: Any) -> float:
    """Credits charged for one SIE response: a dict, or a list with one dict per item.

    Batched ``extract``/``encode`` results repeat the same request block on every item, so a
    list counts each distinct request id once.
    """
    if isinstance(result, list | tuple):
        seen: set[str] = set()
        total = 0.0
        for item in result:
            request = item.get("request") if isinstance(item, Mapping) else None
            request_id = request.get("id") if isinstance(request, Mapping) else None
            if isinstance(request_id, str):
                if request_id in seen:
                    continue
                seen.add(request_id)
            total += _one(item)
        return total
    return _one(result)


def record(credits: float) -> None:
    """Add ``credits`` to the innermost open :func:`tally` (no-op when none is open)."""
    tally_list = _TALLY.get()
    if tally_list is not None and credits:
        tally_list.append(credits)


@contextmanager
def tally() -> Iterator[list[float]]:
    """Collect the credits recorded inside the block; outer tallies see their sum too."""
    outer = _TALLY.get()
    inner: list[float] = []
    token = _TALLY.set(inner)
    try:
        yield inner
    finally:
        _TALLY.reset(token)
        if outer is not None and inner:
            outer.append(sum(inner))
