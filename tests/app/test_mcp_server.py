"""The read-only MCP server answers from the owner API and has no tool that changes anything."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.app.support import WebClient, inbound
from thokdesk.app.runtime import Runtime

mcp = pytest.importorskip("mcp")

from thokdesk.mcp_server import READ_ONLY_TOOLS, build_server  # noqa: E402

WRITE_VERBS = ("approve", "reject", "edit", "send", "cancel", "delete", "set", "update", "create")


async def call(client: WebClient, tool: str, **arguments: Any) -> Any:
    async with mcp.Client(build_server(client), raise_exceptions=True) as session:
        result = await session.call_tool(tool, arguments)
        assert not result.is_error, result.content
        text = result.content[0].text  # type: ignore[union-attr]
        return json.loads(text)


async def test_only_read_only_tools_are_registered(client: WebClient) -> None:
    async with mcp.Client(build_server(client)) as session:
        tools = (await session.list_tools()).tools
    assert sorted(t.name for t in tools) == sorted(READ_ONLY_TOOLS)
    assert not [t.name for t in tools if t.name.startswith(WRITE_VERBS)]
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


async def test_waiting_orders_and_the_reason_for_a_hold(
    client: WebClient, runtime: Runtime
) -> None:
    results = runtime.pipeline.handle(
        inbound("919999900007", "3 cases top ramen, 5 inners dairymilk 20")
    )
    order_id = next(r.message.order_id for r in results if r.message.order_id)
    waiting = await call(client, "list_waiting_orders")
    assert order_id in json.dumps(waiting)
    why = await call(client, "explain_decision", order_id=order_id)
    assert why["status"] == "held" and "overdue_invoice" in why["reasons"]
    assert why["explanation"] and why["lines"][0]["shop_wrote"]
    record = await call(client, "get_order", order_id=order_id)
    assert record["order_id"] == order_id and record["customer_id"] == "C007"


async def test_shop_stock_and_blocked_replies(client: WebClient) -> None:
    khata = await call(client, "shop_khata", customer_id="C007")
    assert khata["customer"]["customer_id"] == "C007"
    assert khata["ledger"]["overdue"]["paise"] > 0
    stock = await call(client, "low_stock")
    assert all(item["low"] for item in stock["items"])
    blocked = await call(client, "blocked_replies", limit=5)
    assert "items" in blocked


async def test_an_unknown_order_is_an_error_not_a_crash(client: WebClient) -> None:
    async with mcp.Client(build_server(client)) as session:
        result = await session.call_tool("get_order", {"order_id": "TD-NOPE"})
    assert result.is_error
