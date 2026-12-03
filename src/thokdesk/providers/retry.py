"""A small retry-with-backoff helper used by the SIE and Sarvam providers."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)


def call_with_retry[T](
    fn: Callable[[], T],
    *,
    is_retryable: Callable[[BaseException], bool],
    retry_after: Callable[[BaseException], float | None] = lambda _exc: None,
    attempts: int = 3,
    base_delay_s: float = 0.5,
    max_delay_s: float = 8.0,
    sleep: Callable[[float], None] = time.sleep,
    label: str = "call",
) -> T:
    """Call ``fn``; on a retryable exception wait and try again, up to ``attempts`` times.

    The wait is ``retry_after(exc)`` when the server gave one (capped at ``max_delay_s``),
    otherwise exponential backoff with up to 25 % jitter. Non-retryable exceptions and the last
    failure propagate unchanged.
    """
    attempt = 1
    while True:
        try:
            return fn()
        except Exception as exc:
            if attempt >= attempts or not is_retryable(exc):
                raise
            hinted = retry_after(exc)
            delay = base_delay_s * 2 ** (attempt - 1) if hinted is None else hinted
            delay = min(max(delay, 0.0), max_delay_s)
            delay += random.uniform(0, delay * 0.25) if hinted is None else 0.0
            logger.warning(
                "%s failed (%s); retry %d/%d in %.1fs",
                label,
                type(exc).__name__,
                attempt,
                attempts - 1,
                delay,
            )
            sleep(delay)
            attempt += 1
