"""End-to-end check of a running ThokDesk server (local or deployed).

Sends one web-chat order as a known shop, waits for the desk's reply, then reads every owner
API the frontend uses. The owner token is read from ``OWNER_DASHBOARD_TOKEN`` (or ``--token``)
and never printed.

    uv run python scripts/smoke_deploy.py http://127.0.0.1:8000
    OWNER_DASHBOARD_TOKEN=... uv run python scripts/smoke_deploy.py https://thokdesk.onrender.com

Exit status: 0 every step passed, 1 a step failed.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable
from typing import Any

import httpx

REPLY_WAIT_S = 90.0


class Smoke:
    """Runs named steps against one server and records the outcome of each."""

    def __init__(self, base_url: str, token: str, timeout: float) -> None:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)
        self.failures = 0

    def get(self, path: str, **params: Any) -> Any:
        """GET a JSON document; raise on a non-2xx status."""
        response = self.http.get(path, params=params or None)
        response.raise_for_status()
        return response.json()

    def step(self, name: str, check: Callable[[], str]) -> Any:
        """Run one step and print ``ok`` or ``FAIL`` with a short detail."""
        started = time.monotonic()
        try:
            detail = check()
        except Exception as err:  # every failure is reported, not raised
            self.failures += 1
            print(f"FAIL  {name}: {type(err).__name__}: {str(err)[:200]}")
            return None
        print(f"ok    {name} ({time.monotonic() - started:.1f}s): {detail}")
        return detail


def run(smoke: Smoke) -> None:
    """The checks, in the order a first-time operator would try them."""
    state: dict[str, Any] = {}

    def health() -> str:
        body = smoke.get("/health")
        return f"status={body.get('status')} version={body.get('version')} mode={body.get('mode')}"

    def meta() -> str:
        body = smoke.get("/api/v1/meta")
        state["meta"] = body
        return f"{body['distributor']} mode={body['mode']} whatsapp={body['whatsapp']}"

    def shop() -> str:
        customers = smoke.get("/api/v1/customers")["items"]
        known = [c for c in customers if c.get("sender_tier", "known") == "known"]
        state["shop"] = (known or customers)[0]
        skus = smoke.get("/api/v1/catalogue", in_stock="true", limit=1)["items"]
        state["sku"] = skus[0]
        return f"{state['shop']['customer_id']} orders {state['sku']['name']}"

    def chat_order() -> str:
        wa_id = state["shop"]["wa_id"]
        after = smoke.get(f"/chat/{wa_id}/messages")["entries"]
        seq = after[-1]["seq"] if after else 0
        text = f"2 case {state['sku']['name']}"
        response = smoke.http.post(f"/chat/{wa_id}", data={"text": text})
        response.raise_for_status()
        deadline = time.monotonic() + REPLY_WAIT_S
        while time.monotonic() < deadline:
            entries = smoke.get(f"/chat/{wa_id}/messages", after=seq)["entries"]
            replies = [e for e in entries if e.get("direction") == "out"]
            if replies:
                return f"reply: {str(replies[-1].get('text') or '')[:80]!r}"
            time.sleep(1.5)
        raise TimeoutError(f"no reply within {REPLY_WAIT_S:.0f}s")

    def order_saved() -> str:
        body = smoke.get("/api/v1/orders", customer_id=state["shop"]["customer_id"], limit=1)
        if not body["items"]:
            raise AssertionError("no order stored for the shop")
        order = body["items"][0]
        return f"{order['order_id']} status={order['status']}"

    def reads() -> str:
        paths = [
            "/api/v1/queue",
            "/api/v1/stats",
            "/api/v1/stock",
            "/api/v1/audit",
            "/api/v1/invoices",
            "/api/v1/payments",
            "/api/v1/insights/dormant",
            "/api/v1/insights/share?by=brand",
            "/api/v1/replenishment/drafts",
            "/api/v1/settings/pricing-policy",
            "/api/v1/settings/rules-policy",
            "/ops/metrics",
        ]
        for path in paths:
            smoke.get(path)
        return f"{len(paths)} endpoints answered"

    required = {"health", "meta", "pick a shop and an item"}
    for name, check in [
        ("health", health),
        ("meta", meta),
        ("pick a shop and an item", shop),
        ("web-chat order gets a reply", chat_order),
        ("order is stored", order_saved),
        ("owner API reads", reads),
    ]:
        if smoke.step(name, check) is None and name in required:
            print("stopping: later steps need this one")
            return


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the checks."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url", help="for example http://127.0.0.1:8000")
    parser.add_argument("--token", default=os.environ.get("OWNER_DASHBOARD_TOKEN", ""))
    parser.add_argument("--timeout", type=float, default=30.0, help="per request, seconds")
    args = parser.parse_args(argv)
    smoke = Smoke(args.base_url, args.token, args.timeout)
    run(smoke)
    print("all steps passed" if smoke.failures == 0 else f"{smoke.failures} step(s) failed")
    return 0 if smoke.failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
