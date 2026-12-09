"""A read-only MCP server over the ThokDesk owner API, for Kiro and other MCP clients.

    THOKDESK_API_URL=https://thokdesk.onrender.com OWNER_DASHBOARD_TOKEN=... uv run thokdesk mcp

It answers questions about the desk (what waits for approval and why, one order's record, a
shop's khata, low stock, replies the gate stopped) by calling the same HTTP API the console
uses. It has no tool that approves, rejects, edits or sends anything: the owner's tap stays the
last step (ADR 0003), and a model talking to this server cannot take it.

Every tool result passes through :func:`thokdesk.privacy.redact.redact_json` before it is
returned, so shopkeeper names, addresses, phone numbers, WhatsApp ids, UPI ids and emails never
leave the desk for the agent. ``MCP_REDACT=false`` turns that off; ``SIE_API_KEY`` adds the SIE
PII model for names and places (the number and id patterns always run).

Needs the optional ``mcp`` extra (``uv sync --extra mcp``).
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx

from thokdesk.privacy.redact import redact_json
from thokdesk.providers.base import EntityFinder

INSTRUCTIONS = (
    "Read-only view of a ThokDesk order desk (a WhatsApp order desk for an Indian FMCG "
    "distributor). Use it to answer questions about orders waiting for approval, why an order "
    "was held or questioned, a shop's credit position, low stock and replies the outbound gate "
    "stopped. Money is in paise in raw fields and formatted in 'display' fields. Demo data is "
    "synthetic. Personal data (names, addresses, phone numbers, WhatsApp ids, UPI ids, emails) "
    "is masked before it leaves the desk. Nothing here can approve, reject, edit or send: only "
    "the owner does that, in the console or on WhatsApp."
)

DEFAULT_PII_MODEL = "superlinked/pii-redact"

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


Get = Callable[..., Any]
"""One GET against the owner API: ``get(path, **params)`` returns the decoded JSON body."""


def list_waiting_orders(get: Get) -> dict[str, Any]:
    """Orders waiting for the owner: awaiting approval or on hold, newest first, each with
    its shop, total and reason codes."""
    return get("/api/v1/queue")


def get_order(get: Get, order_id: str) -> dict[str, Any]:
    """The full stored order record (the JSON the desk keeps), e.g. order_id 'TD-7K3P'."""
    return get(f"/orders/{_path_id(order_id)}.json")


def explain_decision(get: Get, order_id: str) -> dict[str, Any]:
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


def shop_khata(get: Get, customer_id: str) -> dict[str, Any]:
    """One shop's khata: credit limit, outstanding, overdue amount and open invoices, e.g.
    customer_id 'C007'."""
    return get(f"/api/v1/customers/{_path_id(customer_id)}")


def low_stock(get: Get) -> dict[str, Any]:
    """Items with less than one case free to sell."""
    return get("/api/v1/stock", low_only="true")


def blocked_replies(get: Get, limit: int = 20) -> dict[str, Any]:
    """Replies the outbound gate stopped (commitment checker, guard model or kill switch),
    with the reason for each, newest first."""
    return get("/api/v1/outbound/blocked", limit=max(1, min(limit, 200)))


TOOL_FUNCTIONS: dict[str, Callable[..., dict[str, Any]]] = {
    "list_waiting_orders": list_waiting_orders,
    "get_order": get_order,
    "explain_decision": explain_decision,
    "shop_khata": shop_khata,
    "low_stock": low_stock,
    "blocked_replies": blocked_replies,
}
"""The six tool bodies by name. The MCP server and ``/api/v1/kiro/tools`` both run these."""


def make_get(http: httpx.Client) -> Get:
    """A ``get`` that does one GET through ``http`` (base URL and auth already set)."""

    def get(path: str, **params: Any) -> Any:
        response = http.get(path, params={k: v for k, v in params.items() if v is not None})
        if response.status_code == 404:
            raise ValueError(f"Not found: {path}")
        response.raise_for_status()
        return response.json()

    return get


def build_server(
    http: httpx.Client, *, finder: EntityFinder | None = None, redact: bool = True
) -> Any:
    """The MCP server; every tool is one GET through ``http`` (base URL and auth already set).

    With ``redact`` (the default) each tool result is masked by ``redact_json``: patterns always,
    plus ``finder`` (the SIE PII model) for names and places in free-text fields.
    """
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("thokdesk", instructions=INSTRUCTIONS)
    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
    get = make_get(http)

    def guarded(tool: Callable[..., Any]) -> Callable[..., Any]:
        """Mask the tool's result before it leaves the desk; the signature is unchanged."""

        @functools.wraps(tool)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = tool(*args, **kwargs)
            return redact_json(result, finder) if redact else result

        return wrapper

    def described(body: Callable[..., Any]) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Give the registered wrapper the docstring of the shared tool body."""

        def apply(wrapper: Callable[..., Any]) -> Callable[..., Any]:
            wrapper.__doc__ = body.__doc__
            return wrapper

        return apply

    @server.tool("list_waiting_orders", annotations=read_only)
    @guarded
    @described(list_waiting_orders)
    def list_waiting_orders_tool() -> dict[str, Any]:
        return list_waiting_orders(get)

    @server.tool("get_order", annotations=read_only)
    @guarded
    @described(get_order)
    def get_order_tool(order_id: str) -> dict[str, Any]:
        return get_order(get, order_id)

    @server.tool("explain_decision", annotations=read_only)
    @guarded
    @described(explain_decision)
    def explain_decision_tool(order_id: str) -> dict[str, Any]:
        return explain_decision(get, order_id)

    @server.tool("shop_khata", annotations=read_only)
    @guarded
    @described(shop_khata)
    def shop_khata_tool(customer_id: str) -> dict[str, Any]:
        return shop_khata(get, customer_id)

    @server.tool("low_stock", annotations=read_only)
    @guarded
    @described(low_stock)
    def low_stock_tool() -> dict[str, Any]:
        return low_stock(get)

    @server.tool("blocked_replies", annotations=read_only)
    @guarded
    @described(blocked_replies)
    def blocked_replies_tool(limit: int = 20) -> dict[str, Any]:
        return blocked_replies(get, limit)

    return server


def http_from_env() -> httpx.Client:
    """An HTTP client for ``THOKDESK_API_URL`` with ``OWNER_DASHBOARD_TOKEN`` as Bearer token."""
    base = os.environ.get("THOKDESK_API_URL", "http://localhost:8000").rstrip("/")
    token = os.environ.get("OWNER_DASHBOARD_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return httpx.Client(base_url=base, headers=headers, timeout=30.0)


def finder_from_env() -> EntityFinder | None:
    """The SIE PII model when ``SIE_API_KEY`` is set (model from ``SIE_MODEL_PII``), else None."""
    api_key = os.environ.get("SIE_API_KEY", "").strip()
    if not api_key:
        return None
    from thokdesk.providers.sie import SieClient, SieEntityFinder

    model = os.environ.get("SIE_MODEL_PII", "").strip() or DEFAULT_PII_MODEL
    return SieEntityFinder(SieClient(api_key=api_key), model)


def redact_enabled() -> bool:
    """False when ``MCP_REDACT`` is ``false``, ``0``, ``no`` or ``off`` (any case)."""
    return os.environ.get("MCP_REDACT", "").strip().lower() not in {"false", "0", "no", "off"}


def main() -> int:
    """Serve over stdio until the client disconnects."""
    with http_from_env() as http:
        build_server(http, finder=finder_from_env(), redact=redact_enabled()).run()
    return 0


__all__ = [
    "INSTRUCTIONS",
    "READ_ONLY_TOOLS",
    "TOOL_FUNCTIONS",
    "build_server",
    "finder_from_env",
    "http_from_env",
    "main",
    "make_get",
    "redact_enabled",
]
