"""Call POST /api/v1/demo/reset on the running ThokDesk instance.

Reads ``THOKDESK_URL`` (default ``https://thokdesk.onrender.com``) and
``DEMO_RESET_TOKEN`` from the environment.  Uses only the standard library so
it can run as a Render cron job with no extra dependencies.

Retry policy: on a connection error or HTTP 5xx on the first attempt, wait
30 seconds and try once more.  Any failure after the retry (or a 4xx on the
first attempt) causes a non-zero exit.  The token is never printed.

Usage::

    DEMO_RESET_TOKEN=... python scripts/demo_reset.py
    THOKDESK_URL=http://localhost:8000 DEMO_RESET_TOKEN=... python scripts/demo_reset.py
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

DEFAULT_URL = "https://thokdesk.onrender.com"
ENDPOINT = "/api/v1/demo/reset"
TIMEOUT = 60
RETRY_WAIT = 30


def _post(base_url: str, token: str, timeout: int = TIMEOUT) -> tuple[int, bytes]:
    """Send one POST request and return ``(status_code, body_bytes)``.

    Raises ``urllib.error.URLError`` on a network-level failure.  HTTP errors
    with a body (4xx, 5xx) are caught and returned as ``(status, body)`` so
    the caller can decide whether to retry.
    """
    url = base_url.rstrip("/") + ENDPOINT
    req = urllib.request.Request(
        url,
        data=b"",
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def call_reset(
    base_url: str,
    token: str,
    timeout: int = TIMEOUT,
    sleep_fn: Callable[[float], Any] = time.sleep,
) -> int:
    """Call the reset endpoint, retry once on transient errors, return an exit code.

    ``sleep_fn`` is injectable so tests can pass a no-op without patching
    ``time.sleep`` globally.

    Returns 0 on a 2xx response, 1 otherwise.
    """
    attempt = 0
    while True:
        attempt += 1
        transient = False
        status: int | None = None
        body: bytes = b""
        try:
            status, body = _post(base_url, token, timeout)
        except urllib.error.URLError as exc:
            transient = True
            reason = str(exc.reason) if exc.reason else str(exc)
            print(f"attempt {attempt}: connection error: {reason}", file=sys.stderr)

        if not transient:
            assert status is not None
            if 500 <= status <= 599:
                transient = True
                print(f"attempt {attempt}: HTTP {status}", file=sys.stderr)

        if not transient:
            assert status is not None
            if 200 <= status <= 299:
                try:
                    result = json.loads(body)
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                except (json.JSONDecodeError, ValueError) as exc:
                    print(f"error: could not parse response body: {exc}", file=sys.stderr)
                    return 1
                return 0
            else:
                print(f"error: HTTP {status}", file=sys.stderr)
                return 1

        # transient failure — retry once
        if attempt >= 2:
            print("error: failed after retry", file=sys.stderr)
            return 1
        print(f"retrying in {RETRY_WAIT}s …", file=sys.stderr)
        sleep_fn(RETRY_WAIT)


def main() -> None:
    base_url = os.environ.get("THOKDESK_URL", DEFAULT_URL)
    token = os.environ.get("DEMO_RESET_TOKEN", "")
    if not token:
        print("error: DEMO_RESET_TOKEN is not set", file=sys.stderr)
        sys.exit(1)
    sys.exit(call_reset(base_url, token))


if __name__ == "__main__":
    main()
