"""JSON helpers for language-model output.

* :func:`extract_json_object` pulls one JSON object out of model text (reasoning blocks and
  Markdown fences are tolerated).
* :func:`validate_json` checks an instance against the JSON Schema subset ThokDesk uses
  (``type``, ``enum``, ``const``, ``properties``, ``required``, ``additionalProperties: false``,
  ``items``, ``minimum``, ``maximum``, ``anyOf`` / ``oneOf``). Unknown keywords are ignored.
* :func:`minimal_instance` builds the smallest value that satisfies such a schema (used by the
  offline fakes).

No third-party ``jsonschema`` dependency: the subset is small and the code is easy to audit.
"""

from __future__ import annotations

import json
import re
from typing import Any

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

_TYPE_CHECKS: dict[str, Any] = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, int | float) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def strip_reasoning(text: str) -> str:
    """Remove ``<think>…</think>`` blocks, and anything before a dangling ``</think>``."""
    text = _THINK_RE.sub("", text)
    if "</think>" in text.lower():
        text = re.split(r"</think>", text, flags=re.IGNORECASE)[-1]
    return text.strip()


def extract_json_object(text: str) -> dict[str, Any]:
    """Return the first JSON object found in ``text``.

    Fenced blocks (```json … ```) are tried before the bare text. Raises ``ValueError`` when no
    object can be decoded.
    """
    cleaned = strip_reasoning(text)
    candidates = [m.group(1) for m in _FENCE_RE.finditer(cleaned)] + [cleaned]
    decoder = json.JSONDecoder()
    for candidate in candidates:
        for start, char in enumerate(candidate):
            if char != "{":
                continue
            try:
                value, _ = decoder.raw_decode(candidate, start)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    raise ValueError("no JSON object found in model output")


def validate_json(instance: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    """Return human-readable violations of ``schema`` by ``instance`` (empty list = valid)."""
    for key in ("anyOf", "oneOf"):
        if key in schema:
            branches = [validate_json(instance, sub, path) for sub in schema[key]]
            if all(branches):
                return [f"{path}: matches none of {key}"]
    errors = _check_scalar_rules(instance, schema, path)
    if errors:
        return errors
    if isinstance(instance, dict):
        errors.extend(_check_object(instance, schema, path))
    elif isinstance(instance, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(instance):
            errors.extend(validate_json(item, schema["items"], f"{path}[{index}]"))
    return errors


def _check_scalar_rules(instance: Any, schema: dict[str, Any], path: str) -> list[str]:
    expected = schema.get("type")
    if expected is not None:
        types = expected if isinstance(expected, list) else [expected]
        known = [t for t in types if t in _TYPE_CHECKS]
        if known and not any(_TYPE_CHECKS[t](instance) for t in known):
            return [f"{path}: expected {'/'.join(known)}, got {type(instance).__name__}"]
    if "enum" in schema and instance not in schema["enum"]:
        return [f"{path}: {instance!r} not in {schema['enum']!r}"]
    if "const" in schema and instance != schema["const"]:
        return [f"{path}: expected {schema['const']!r}"]
    if isinstance(instance, int | float) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            return [f"{path}: {instance} < minimum {schema['minimum']}"]
        if "maximum" in schema and instance > schema["maximum"]:
            return [f"{path}: {instance} > maximum {schema['maximum']}"]
    return []


def _check_object(instance: dict[str, Any], schema: dict[str, Any], path: str) -> list[str]:
    errors: list[str] = []
    properties: dict[str, Any] = schema.get("properties", {})
    for name in schema.get("required", []):
        if name not in instance:
            errors.append(f"{path}.{name}: required")
    for name, value in instance.items():
        if name in properties:
            errors.extend(validate_json(value, properties[name], f"{path}.{name}"))
        elif schema.get("additionalProperties") is False:
            errors.append(f"{path}.{name}: not allowed")
    return errors


def minimal_instance(schema: dict[str, Any]) -> Any:
    """The smallest value satisfying ``schema``: first enum value, ``""``, ``0``, ``[]``, ...

    Objects get every declared property, so callers can index any key safely.
    """
    for key in ("const", "default"):
        if key in schema:
            return schema[key]
    if schema.get("enum"):
        return schema["enum"][0]
    for key in ("anyOf", "oneOf"):
        if schema.get(key):
            return minimal_instance(schema[key][0])
    expected = schema.get("type", "object" if "properties" in schema else "null")
    if isinstance(expected, list):
        non_null = [t for t in expected if t != "null"]
        expected = non_null[0] if non_null else "null"
    if expected == "object":
        return {name: minimal_instance(sub) for name, sub in schema.get("properties", {}).items()}
    if expected in ("integer", "number"):
        floor = schema.get("minimum", 0)
        return int(floor) if expected == "integer" else float(floor)
    return {"array": [], "string": "", "boolean": False}.get(expected)
