"""Offline tests: the MCP server masks personal data in every tool result.

The owner API is replaced by ``httpx.MockTransport``; no SIE or network call is made.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

pytest.importorskip("mcp")

from thokdesk import mcp_server
from thokdesk.providers.fakes import FailingProvider, FakeEntityFinder
from thokdesk.providers.sie import SieEntityFinder

QUEUE = {
    "orders": [
        {
            "order_id": "TD-7K3P",
            "customer_id": "C007",
            "wa_id": "919812345678",
            "shop": "Ramesh Kirana Store",
            "owner_name": "Ramesh Gupta",
            "total_paise": 1250000,
            "display": "₹12,500.00",
            "created_at": "2026-12-09T10:30:00+05:30",
            "message": "Ramesh bol raha hu, 10 peti Maggi bhej do, call 98123 45678",
        }
    ]
}
DETAIL = {
    "view": {
        "order_id": "TD-7K3P",
        "status": "HOLD",
        "shop": "Ramesh Kirana Store",
        "subtotal": 1250000,
        "reasons": ["CREDIT_OVER_LIMIT"],
        "lines": [
            {
                "heard": "maggi 10 peti",
                "product": "NDL-MAGGI-MASALA-70",
                "confidence": 97,
                "match": "EXACT",
                "qty": 10,
                "unit": "case",
                "total": 1250000,
                "reasons": [],
            }
        ],
    },
    "audit": [{"event": "decision", "payload": {"explanation": ["Over credit limit"]}}],
}


def _http(routes: dict[str, Any]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        body = routes.get(request.url.path)
        if body is None:
            return httpx.Response(404, json={"detail": "not found"})
        return httpx.Response(200, json=body)

    return httpx.Client(base_url="http://desk.test", transport=httpx.MockTransport(handler))


def _call(server: Any, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    result = asyncio.run(server.call_tool(tool, arguments or {}))
    assert not result.is_error
    return result.structured_content


def _server(**kwargs: Any) -> Any:
    routes = {"/api/v1/queue": QUEUE, "/api/v1/orders/TD-7K3P": DETAIL}
    return mcp_server.build_server(_http(routes), **kwargs)


def test_queue_masks_wa_id_name_and_phone_but_keeps_ids_and_amounts() -> None:
    finder = FakeEntityFinder(words={"Ramesh Gupta": "person", "Ramesh": "person"})
    order = _call(_server(finder=finder), "list_waiting_orders")["orders"][0]
    assert order["wa_id"] == "[PHONE]"
    assert order["owner_name"] == "[PERSON]"
    assert order["shop"] == "[PERSON] Kirana Store"
    assert order["message"] == "[PERSON] bol raha hu, 10 peti Maggi bhej do, call [PHONE]"
    assert order["order_id"] == "TD-7K3P"
    assert order["customer_id"] == "C007"
    assert order["total_paise"] == 1250000
    assert order["display"] == "₹12,500.00"
    assert order["created_at"] == "2026-12-09T10:30:00+05:30"


def test_numbers_are_masked_even_when_the_model_is_down() -> None:
    order = _call(_server(finder=FailingProvider()), "list_waiting_orders")["orders"][0]  # type: ignore[arg-type]
    assert order["wa_id"] == "[PHONE]"
    assert order["message"].endswith("call [PHONE]")
    assert "Ramesh" in order["owner_name"]


def test_numbers_are_masked_without_any_finder() -> None:
    order = _call(_server(), "list_waiting_orders")["orders"][0]
    assert order["wa_id"] == "[PHONE]"
    assert "98123" not in json.dumps(order)


def test_explain_decision_keeps_sku_and_figures() -> None:
    finder = FakeEntityFinder(words={"Ramesh": "person"})
    result = _call(_server(finder=finder), "explain_decision", {"order_id": "TD-7K3P"})
    assert result["shop"] == "[PERSON] Kirana Store"
    assert result["order_id"] == "TD-7K3P"
    assert result["subtotal"] == 1250000
    line = result["lines"][0]
    assert line["matched_pack"] == "NDL-MAGGI-MASALA-70"
    assert line["line_total"] == 1250000
    assert line["confidence_percent"] == 97


def test_redaction_can_be_turned_off() -> None:
    order = _call(_server(redact=False), "list_waiting_orders")["orders"][0]
    assert order["wa_id"] == "919812345678"
    assert order["owner_name"] == "Ramesh Gupta"


def test_every_tool_is_read_only_and_listed() -> None:
    tools = asyncio.run(_server().list_tools())
    assert sorted(t.name for t in tools) == sorted(mcp_server.READ_ONLY_TOOLS)
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


def test_instructions_say_personal_data_is_masked() -> None:
    assert "masked before it leaves the desk" in mcp_server.INSTRUCTIONS


def test_unknown_order_still_raises() -> None:
    with pytest.raises(Exception) as caught:
        asyncio.run(_server().call_tool("explain_decision", {"order_id": "TD-NOPE"}))
    cause = caught.value.__cause__
    assert isinstance(cause, ValueError) or "Not found" in str(caught.value)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("SIE_API_KEY", "SIE_MODEL_PII", "MCP_REDACT"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_finder_from_env_without_key_is_none(clean_env: pytest.MonkeyPatch) -> None:
    assert mcp_server.finder_from_env() is None
    clean_env.setenv("SIE_API_KEY", "  ")
    assert mcp_server.finder_from_env() is None


def test_finder_from_env_builds_sie_finder_with_default_and_override(
    clean_env: pytest.MonkeyPatch,
) -> None:
    clean_env.setenv("SIE_API_KEY", "test-key-not-real")
    finder = mcp_server.finder_from_env()
    assert isinstance(finder, SieEntityFinder)
    assert finder.model == "superlinked/pii-redact"
    clean_env.setenv("SIE_MODEL_PII", "example/other-pii")
    other = mcp_server.finder_from_env()
    assert isinstance(other, SieEntityFinder)
    assert other.model == "example/other-pii"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, True),
        ("true", True),
        ("1", True),
        ("anything", True),
        ("false", False),
        ("FALSE", False),
        ("0", False),
        ("no", False),
        ("Off", False),
    ],
)
def test_redact_enabled(clean_env: pytest.MonkeyPatch, value: str | None, expected: bool) -> None:
    if value is not None:
        clean_env.setenv("MCP_REDACT", value)
    assert mcp_server.redact_enabled() is expected


def test_main_passes_env_choices_to_build_server(clean_env: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class _Server:
        def run(self) -> None:
            seen["ran"] = True

    def fake_build(http: httpx.Client, **kwargs: Any) -> _Server:
        seen.update(kwargs)
        return _Server()

    clean_env.setenv("MCP_REDACT", "off")
    clean_env.setattr(mcp_server, "build_server", fake_build)
    assert mcp_server.main() == 0
    assert seen == {"finder": None, "redact": False, "ran": True}


def test_architecture_doc_has_the_privacy_section() -> None:
    doc = Path(__file__).parents[2] / "docs" / "architecture.md"
    text = doc.read_text(encoding="utf-8")
    assert "## Privacy at the agent boundary" in text
    section = text.split("## Privacy at the agent boundary", 1)[1]
    assert "owner console" in section.split("\n## ", 1)[0]
