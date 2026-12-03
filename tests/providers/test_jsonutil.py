"""JSON extraction from model text, schema validation and minimal instances."""

from __future__ import annotations

import pytest

from thokdesk.providers.jsonutil import (
    extract_json_object,
    minimal_instance,
    strip_reasoning,
    validate_json,
)

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"enum": ["order", "other"]},
        "count": {"type": "integer", "minimum": 0, "maximum": 50},
        "note": {"type": ["string", "null"]},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"product_text": {"type": "string"}},
                "required": ["product_text"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["intent", "lines"],
}


@pytest.mark.parametrize(
    "text",
    [
        '{"a": 1}',
        '<think>user wants {"no": 1}</think>\n{"a": 1}',
        'Sure! Here it is:\n```json\n{"a": 1}\n```',
        'reasoning without opening tag</think> {"a": 1} trailing words',
        'noise { not json } then {"a": 1}',
    ],
)
def test_extract_json_object(text: str) -> None:
    assert extract_json_object(text) == {"a": 1}


def test_extract_json_object_rejects_arrays_and_prose() -> None:
    with pytest.raises(ValueError):
        extract_json_object("[1, 2] and no object")
    with pytest.raises(ValueError):
        extract_json_object("Sorry, I can't help.")


def test_strip_reasoning() -> None:
    assert strip_reasoning("<THINK>x</THINK> Namaste") == "Namaste"


def test_valid_instance_has_no_errors() -> None:
    instance = {"intent": "order", "count": 3, "note": None, "lines": [{"product_text": "maggi"}]}
    assert validate_json(instance, SCHEMA) == []


@pytest.mark.parametrize(
    ("instance", "fragment"),
    [
        ({"lines": []}, "$.intent: required"),
        ({"intent": "refund", "lines": []}, "not in"),
        ({"intent": "order", "lines": [], "count": True}, "expected integer"),
        ({"intent": "order", "lines": [], "count": 99}, "maximum"),
        ({"intent": "order", "lines": [{}]}, "$.lines[0].product_text: required"),
        ({"intent": "order", "lines": [{"product_text": "x", "qty": 2}]}, "not allowed"),
        ([], "expected object"),
    ],
)
def test_violations_are_reported(instance: object, fragment: str) -> None:
    errors = validate_json(instance, SCHEMA)
    assert any(fragment in error for error in errors), errors


def test_any_of() -> None:
    schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert validate_json(3, schema) == []
    assert validate_json(2.5, schema)


def test_minimal_instance_validates_and_fills_every_property() -> None:
    instance = minimal_instance(SCHEMA)
    assert instance == {"intent": "order", "count": 0, "note": "", "lines": []}
    assert validate_json(instance, SCHEMA) == []
    assert minimal_instance({"type": "number", "minimum": 1.5}) == 1.5
    assert minimal_instance({"const": "x"}) == "x"
    assert minimal_instance({"oneOf": [{"type": "boolean"}]}) is False
