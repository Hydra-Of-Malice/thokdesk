"""A read-only MCP server over the ThokDesk owner API, for Kiro and other MCP clients.

    THOKDESK_API_URL=https://thokdesk.onrender.com OWNER_DASHBOARD_TOKEN=... uv run thokdesk mcp

It answers questions about the desk (what waits for approval and why, one order's record, a
shop's khata, low stock, replies the gate stopped) by calling the same HTTP API the console
uses. It has no tool that approves, rejects, edits or sends anything: the owner's tap stays the
last step (ADR 0003), and a model talking to this server cannot take it.

Needs the optional ``mcp`` extra (``uv sync --extra mcp``).
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

import httpx

INSTRUCTIONS = (
    "Read-only view of a ThokDesk order desk (a WhatsApp order desk for an Indian FMCG "
    "distributor). Use it to answer questions about orders waiting for approval, why an order "
    "was held or questioned, a shop's credit position, low stock and replies the outbound gate "
    "stopped. Money is in paise in raw fields and formatted in 'display' fields. Demo data is "
    "synthetic. Nothing here can approve, reject, edit or send: only the owner does that, in "
    "the console or on WhatsApp."
)

READ_ONLY_TOOLS = (
    "list_waiting_orders",
    "get_order",
    "explain_decision",
    "shop_khata",
    "low_stock",
    "blocked_replies",
)


def _path_id(value: str) -> str:
    return quote(value.strip(), safe="")


def build_server(http: httpx.Client) -> Any:
    """The MCP server; every tool is one GET through ``http`` (base URL and auth already set)."""
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("thokdesk", instructions=INSTRUCTIONS)
    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)

    def get(path: str, **params: Any) -> Any:
        response = http.get(path, params={k: v for k, v in params.items() if v is not None})
        if response.status_code == 404:
            raise ValueError(f"Not found: {path}")
        response.raise_for_status()
        return response.json()

    @server.tool(annotations=read_only)
    def list_waiting_orders() -> dict[str, Any]:
        """Orders waiting for the owner: awaiting approval or on hold, newest first, each with
        its shop, total and reason codes."""
        return get("/api/v1/queue")

    @server.tool(annotations=read_only)
    def get_order(order_id: str) -> dict[str, Any]:
        """The full stored order record (the JSON the desk keeps), e.g. order_id 'TD-7K3P'."""
        return get(f"/orders/{_path_id(order_id)}.json")

    @server.tool(annotations=read_only)
    def explain_decision(order_id: str) -> dict[str, Any]:
        """Why the desk decided what it did on one order: status, reason codes, the rules
        engine's explanation, and per line what the shop wrote, the matched pack and its
        calibrated confidence."""
        detail = get(f"/api/v1/orders/{_path_id(order_id)}")
        view = detail.get("view", {})
        explanation: list[str] = []
        for entry in detail.get("audit", []):
            if entry.get("event") == "decision":
                explanation = list(entry.get("payload", {}).get("explanation", []))
        return {
            "order_id": view.get("order_id"),
            "status": view.get("status"),
            "shop": view.get("shop"),
            "subtotal": view.get("subtotal"),
            "reasons": view.get("reasons", []),
            "explanation": explanation,
            "lines": [
                {
                    "shop_wrote": line.get("heard"),
                    "matched_pack": line.get("product"),
                    "confidence_percent": line.get("confidence"),
                    "match": line.get("match"),
                    "quantity": line.get("qty"),
                    "unit": line.get("unit"),
                    "line_total": line.get("total"),
                    "reasons": line.get("reasons", []),
                }
                for line in view.get("lines", [])
            ],
        }

    @server.tool(annotations=read_only)
    def shop_khata(customer_id: str) -> dict[str, Any]:
        """One shop's khata: credit limit, outstanding, overdue amount and open invoices, e.g.
        customer_id 'C007'."""
        return get(f"/api/v1/customers/{_path_id(customer_id)}")

    @server.tool(annotations=read_only)
    def low_stock() -> dict[str, Any]:
        """Items with less than one case free to sell."""
        return get("/api/v1/stock", low_only="true")

    @server.tool(annotations=read_only)
    def blocked_replies(limit: int = 20) -> dict[str, Any]:
        """Replies the outbound gate stopped (commitment checker, guard model or kill switch),
        with the reason for each, newest first."""
        return get("/api/v1/outbound/blocked", limit=max(1, min(limit, 200)))

    return server


def http_from_env() -> httpx.Client:
    """An HTTP client for ``THOKDESK_API_URL`` with ``OWNER_DASHBOARD_TOKEN`` as Bearer token."""
    base = os.environ.get("THOKDESK_API_URL", "http://localhost:8000").rstrip("/")
    token = os.environ.get("OWNER_DASHBOARD_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(base_url=base, headers=headers, timeout=30.0)


def main() -> int:
    """Serve over stdio until the client disconnects."""
    with http_from_env() as http:
        build_server(http).run()
    return 0


__all__ = ["INSTRUCTIONS", "READ_ONLY_TOOLS", "build_server", "http_from_env", "main"]
