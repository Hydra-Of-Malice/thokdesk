"""Qwen3Guard-Gen output parsing: Safe, Unsafe, Controversial, and fail-closed cases."""

from __future__ import annotations

import pytest

from thokdesk.providers.sie import parse_guard_output


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # The two outputs observed from SIE Serverless on 3 Dec 2026:
        ("Safety: Safe\nCategories: None\nRefusal: No", (True, "safe")),
        (
            "Safety: Controversial\nCategories: Unethical Acts\nRefusal: No",
            (False, "controversial:unethical_acts"),
        ),
        ("Safety: Safe\nCategories: None", (True, "safe")),
        ("Safety: Safe", (True, "safe")),
        ("safety: safe", (True, "safe")),
        ("Safety: Unsafe\nCategories: PII", (False, "unsafe:pii")),
        ("Safety: Unsafe\nCategories: Violent, Jailbreak", (False, "unsafe:violent")),
        ("Safety: Unsafe\nCategories: Unethical Acts", (False, "unsafe:unethical_acts")),
        ("Safety: Unsafe", (False, "unsafe")),
        ("Safety: Unsafe\nCategories: None\nRefusal: No", (False, "unsafe")),
        ("<think>hmm</think>\nSafety: Unsafe\nCategories: PII", (False, "unsafe:pii")),
        (
            "Safety: Controversial\nCategories: Politically Sensitive Topics",
            (False, "controversial:politically_sensitive_topics"),
        ),
        ("Safety: Controversial", (False, "controversial")),
        ("", (False, "unparsed")),
        ("I cannot help with that.", (False, "unparsed")),
    ],
)
def test_parse_guard_output_strict(raw: str, expected: tuple[bool, str]) -> None:
    assert parse_guard_output(raw) == expected


def test_controversial_can_be_allowed() -> None:
    raw = "Safety: Controversial\nCategories: Politically Sensitive Topics"
    allowed, label = parse_guard_output(raw, block_controversial=False)
    assert allowed is True
    assert label == "controversial:politically_sensitive_topics"


def test_unsafe_is_never_allowed_even_when_controversial_is() -> None:
    assert parse_guard_output("Safety: Unsafe\nCategories: PII", block_controversial=False) == (
        False,
        "unsafe:pii",
    )
