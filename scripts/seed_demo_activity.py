"""Fill a running ThokDesk server with a day of demo activity, through its public APIs.

Every order goes through the real desk: shops send messages in the web chat, confirm the
read-back with its button, and the owner approves or rejects through the JSON API. Some
approved orders are dispatched and delivered (which raises invoices), some shops pay, and a
purchase order is drafted for stock that runs low. Nothing is written to the database directly.

    uv run python scripts/seed_demo_activity.py http://127.0.0.1:8000
    uv run python scripts/seed_demo_activity.py https://thokdesk.pallabdas.me --orders 24

The owner token is read from ``OWNER_DASHBOARD_TOKEN`` (or ``--token``); a server with
``OWNER_LOGIN=false`` needs none. Only for servers that run on the synthetic seed data.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import time
from datetime import date
from typing import Any

import httpx

REPLY_WAIT_S = 60.0
CONFIRM_WORDS = ("haan", "sahi", "confirm", "yes", "हाँ", "ठीक")
DEMO_SAMPLES = [
    ("Bansal Traders", "40 peti monaco ₹128 lagao"),
    ("Yadav Kirana", "munch 10 wala 2 dabba, wheel 500 gram 2 peti"),
    ("Aggarwal Provision Store", "clinic plus 1 rupay 1 peti, bourbon 30 wala 2 peti"),
    ("Jain Super Store", "1 peti fortune tel"),
    ("Gupta Kirana Store", "टॉप रामेन 1 पेटी, लाइफबॉय 100 ग्राम 2 पेटी"),
]


class Desk:
    """A thin client for the chat and owner APIs of one server."""

    def __init__(self, base_url: str, token: str, timeout: float) -> None:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)

    def get(self, path: str, **params: Any) -> Any:
        response = self.http.get(path, params=params or None)
        response.raise_for_status()
        return response.json()

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        response = self.http.post(path, json=body or {})
        response.raise_for_status()
        return response.json()

    def last_seq(self, wa_id: str) -> int:
        entries = self.get(f"/chat/{wa_id}/messages")["entries"]
        return entries[-1]["seq"] if entries else 0

    def say(self, wa_id: str, **form: str) -> list[dict[str, Any]]:
        """Send one chat message (text or button tap) and wait for the desk's replies."""
        after = self.last_seq(wa_id)
        self.http.post(f"/chat/{wa_id}", data=form).raise_for_status()
        deadline = time.monotonic() + REPLY_WAIT_S
        while time.monotonic() < deadline:
            time.sleep(1.0)
            entries = self.get(f"/chat/{wa_id}/messages", after=after)["entries"]
            replies = [e for e in entries if e.get("direction") == "out"]
            if replies:
                time.sleep(1.0)  # a second reply (a hold notice, a quote) may follow
                entries = self.get(f"/chat/{wa_id}/messages", after=after)["entries"]
                return [e for e in entries if e.get("direction") == "out"]
        return []

    def latest_order(self, customer_id: str) -> dict[str, Any] | None:
        items = self.get("/api/v1/orders", customer_id=customer_id, limit=1)["items"]
        return items[0] if items else None


def _buttons(replies: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [b for reply in replies for b in reply.get("buttons") or []]


def _confirm_button(buttons: list[dict[str, str]]) -> dict[str, str] | None:
    for button in buttons:
        if any(word in button["title"].lower() for word in CONFIRM_WORDS):
            return button
    return None


def place(desk: Desk, shop: dict[str, Any], text: str) -> str:
    """Send an order, answer one clarification with the first option, confirm the read-back."""
    wa_id = shop["wa_id"]
    replies = desk.say(wa_id, text=text)
    for _ in range(2):
        buttons = _buttons(replies)
        confirm = _confirm_button(buttons)
        if confirm is not None:
            desk.say(wa_id, button_id=confirm["id"], button_title=confirm["title"])
            break
        if not buttons:
            break
        choice = buttons[0]  # a clarification: take the first product offered
        replies = desk.say(wa_id, button_id=choice["id"], button_title=choice["title"])
    order = desk.latest_order(shop["customer_id"])
    return f"{order['order_id']} {order['status']}" if order else "no order"


def fulfil(desk: Desk, order_ids: list[str], deliver: bool) -> list[str]:
    out = []
    for order_id in order_ids:
        try:
            desk.post(f"/api/v1/orders/{order_id}/dispatch")
            if deliver:
                desk.post(f"/api/v1/orders/{order_id}/deliver")
            out.append(f"{order_id} {'delivered' if deliver else 'dispatched'}")
        except httpx.HTTPStatusError as err:
            out.append(f"{order_id} refused ({err.response.status_code}: {err.response.text[:80]})")
    return out


def pay(desk: Desk, rng: random.Random, limit: int) -> list[str]:
    """Record a payment against some open invoices: a few in full, a few in part."""
    out = []
    invoices = desk.get("/api/v1/invoices", limit=200)["items"]
    open_invoices = [i for i in invoices if i["outstanding"]["paise"] > 0]
    rng.shuffle(open_invoices)
    for n, invoice in enumerate(open_invoices[:limit]):
        balance = invoice["outstanding"]["paise"]
        amount = balance if n % 2 == 0 else max(100, (balance // 2) // 100 * 100)
        body = {
            "customer_id": invoice["customer_id"],
            "amount_paise": amount,
            "mode": rng.choice(["upi", "cash", "neft", "cheque"]),
            "reference": f"DEMO-{rng.randrange(10**6, 10**7)}",
            "received_on": date.today().isoformat(),
        }
        try:
            desk.post("/api/v1/payments", body)
            out.append(f"{invoice['customer_id']} paid ₹{amount / 100:,.0f}")
        except httpx.HTTPStatusError as err:
            out.append(f"{invoice['customer_id']} refused ({err.response.status_code})")
    return out


def restock(desk: Desk, trigger: str | None) -> str:
    """Draft one purchase order for the lowest-stock SKUs from a single supplier."""
    catalogue = {s["sku_id"]: s for s in desk.get("/api/v1/catalogue", limit=200)["items"]}
    # Demand comes from approved orders, so offer terms for what shops bought plus what runs low.
    booked = desk.get("/api/v1/orders", status="approved,dispatched,delivered", limit=100)
    wanted: list[str] = []
    if trigger:
        order = desk.get(f"/api/v1/orders/{trigger}")["order"]
        wanted += [line["sku_id"] for line in order["lines"] if line.get("sku_id")]
    for summary in booked["items"]:
        order = desk.get(f"/api/v1/orders/{summary['order_id']}")["order"]
        wanted += [line["sku_id"] for line in order["lines"] if line.get("sku_id")]
    levels = desk.get("/api/v1/stock", limit=200)["items"]
    wanted += [s["sku_id"] for s in levels if s.get("low") or s["available_pieces"] == 0]
    low = [{"sku_id": sku_id} for sku_id in dict.fromkeys(wanted) if sku_id in catalogue]
    # A cycle count finds a few of the busiest SKUs short, so the planner has something to buy.
    by_sku = {s["sku_id"]: s for s in levels}
    for level in low[:6]:
        stock = by_sku.get(level["sku_id"])
        if stock is None:
            continue
        target = stock["reserved_pieces"] + catalogue[level["sku_id"]]["pieces_per_case"]
        if stock["on_hand_pieces"] > target:
            desk.post(
                f"/api/v1/stock/{level['sku_id']}/adjust",
                {"set_on_hand": target, "reason": "demo cycle count: shelf short"},
            )
    terms = []
    for level in low[:25]:
        sku = catalogue[level["sku_id"]]
        case_price = sku["price_point"]["paise"] or sku["mrp"]["paise"]
        terms.append(
            {
                "sku_id": sku["sku_id"],
                "supplier_id": "SUP-DEMO-CFA",
                "lead_time_days": 3,
                "case_pack": sku["pieces_per_case"],
                "moq_cases": 1,
                "price_per_case_paise": int(case_price * sku["pieces_per_case"] * 0.82),
            }
        )
    try:
        body: dict[str, Any] = {"terms": terms}
        if trigger:
            body["trigger_order_id"] = trigger
        draft = desk.post("/api/v1/replenishment/drafts", body)
    except httpx.HTTPStatusError as err:
        return f"draft refused ({err.response.status_code}: {err.response.text[:120]})"
    return (
        f"draft {draft.get('po_draft_id', '?')}: {len(draft.get('lines', []))} line(s), "
        f"{len(draft.get('held_lines', []))} held for the owner's answer"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url")
    parser.add_argument("--token", default=os.environ.get("OWNER_DASHBOARD_TOKEN", ""))
    parser.add_argument("--orders", type=int, default=18, help="generated orders to place")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)
    rng = random.Random(args.seed)
    desk = Desk(args.base_url, args.token, args.timeout)

    shops = [s for s in desk.get("/api/v1/customers", limit=200)["items"] if s.get("wa_id")]
    by_name = {s["shop_name"]: s for s in shops}
    known = [s for s in shops if s.get("sender_tier", "known") == "known"]
    skus = desk.get("/api/v1/catalogue", in_stock="true", limit=200)["items"]
    print(f"{len(known)} shops, {len(skus)} SKUs in stock")

    print("== orders confirmed by shops")
    short = by_name.get("Khan General Store")
    trigger = None
    if short is not None:  # a part-filled order: its shortfall drives the purchase order
        outcome = place(desk, short, "2 peti haldiram bhujia 1 kg")
        trigger = outcome.split()[0] if outcome.startswith("TD-") else None
        print("  Khan General Store (part-fill) ->", outcome)
    held: set[str] = set()  # a shop on credit hold gets one held order, not a pile of them
    for _ in range(args.orders):
        candidates = [s for s in known if s["customer_id"] not in held] or known
        shop = rng.choice(candidates)
        lines = rng.sample(skus, rng.randint(1, 3))
        text = ", ".join(f"{rng.randint(1, 4)} peti {sku['name']}" for sku in lines)
        outcome = place(desk, shop, text)
        if outcome.endswith(" held"):
            held.add(shop["customer_id"])
        print(" ", shop["shop_name"], "->", outcome)

    print("== owner decisions")
    queue = desk.get("/api/v1/queue")["items"]
    holds = [(i["order_id"], i["version"]) for i in queue if i["status"] == "held"]
    pending = [(i["order_id"], i["version"]) for i in queue if i["status"] != "held"]
    print(f"  {len(holds)} credit hold(s) left for the owner")
    keep = max(2, len(pending) // 4)  # leave some for the Approvals page
    for order_id, version in pending[keep:]:
        body = {"decision": "approve", "version": version}
        try:
            after = desk.post(f"/api/v1/orders/{order_id}/decision", body)
            print("  approve", order_id, "->", after["summary"]["status"])
        except httpx.HTTPStatusError as err:
            print("  approve", order_id, "refused", err.response.status_code)
    if pending[:keep]:
        order_id, version = pending[0]
        try:
            after = desk.post(
                f"/api/v1/orders/{order_id}/decision", {"decision": "reject", "version": version}
            )
            print("  reject", order_id, "->", after["summary"]["status"])
        except httpx.HTTPStatusError as err:
            print("  reject", order_id, "refused", err.response.status_code)

    print("== dispatch and delivery")
    approved = [
        o["order_id"]
        for o in desk.get("/api/v1/orders", status="approved", limit=100)["items"]
        if o["order_id"] != trigger  # the purchase order below needs it still approved
    ]
    half = len(approved) * 2 // 3
    for line in fulfil(desk, approved[:half], deliver=True) + fulfil(
        desk, approved[half : half + 2], deliver=False
    ):
        print(" ", line)

    print("== payments")
    for line in pay(desk, rng, limit=6):
        print(" ", line)

    print("== restock")
    print(" ", restock(desk, trigger))

    print("== demo samples (holds, part-fill, price ask, pack question)")
    for name, text in DEMO_SAMPLES:
        shop = by_name.get(name)
        if shop is None:
            continue
        replies = desk.say(shop["wa_id"], text=text)
        first = (replies[0].get("text") or "").splitlines()[0][:70] if replies else "no reply"
        print(f"  {name}: {first}")

    stats = desk.get("/api/v1/stats", days=30)
    print("== done:", {k: v for k, v in stats.items() if isinstance(v, int | float)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
