"""A scripted ``StructuredLLM`` for extraction tests: canned replies, recorded calls, no network."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ScriptedLLM:
    """Returns ``replies`` in order; an ``Exception`` in the script is raised instead."""

    replies: list[Any]
    name: str = "scripted-llm"
    calls: list[dict[str, Any]] = field(default_factory=list)

    def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> dict[str, Any]:
        """Record the call and play the next scripted reply."""
        self.calls.append(
            {"system": system, "prompt": prompt, "schema": schema, "max_tokens": max_tokens}
        )
        if not self.replies:
            raise AssertionError("ScriptedLLM called more often than scripted")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def span(
    product: str,
    quantity: str | None = None,
    *,
    code: str | None = None,
    price: str | None = None,
) -> dict[str, Any]:
    """One LLM line in the shape of ``RESPONSE_SCHEMA``."""
    return {
        "product_text": product,
        "quantity_text": quantity,
        "buyer_item_code": code,
        "asked_unit_price_text": price,
    }


def reply(intent: str, *lines: dict[str, Any], flagged: bool = False) -> dict[str, Any]:
    """A full LLM response in the shape of ``RESPONSE_SCHEMA``."""
    return {"intent": intent, "lines": list(lines), "instruction_like_content": flagged}
