"""Mask personal data before order-desk text leaves for an outside AI agent.

Two layers, in this order:

=====================  ==================================================  ===================
Layer                  What it finds                                       Mask token
=====================  ==================================================  ===================
Patterns (always on)   Indian mobile numbers, 12-digit WhatsApp ids         ``[PHONE]``
                       UPI ids (``name@bank``)                             ``[UPI]``
                       Emails (``name@domain.tld``)                        ``[EMAIL]``
SIE PII model          names, street addresses and cities in free text     ``[PERSON]``,
(``EntityFinder``)     (plus anything it finds of the other labels)        ``[ADDRESS]``, ...
=====================  ==================================================  ===================

The patterns never depend on the model: a live check of ``superlinked/pii-redact`` found a name,
an email and a place but missed a phone number, and when SIE is down the numbers must still be
masked. The model therefore sees text that the patterns have already masked, so numbers and ids
are not sent to it either. A model span that overlaps an existing token is dropped, so tokens
never nest and masking the output again changes nothing.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection
from typing import Any

from thokdesk.providers.base import EntityFinder, ProviderError

__all__ = ["PII_LABELS", "TEXT_KEYS", "redact_json", "redact_text"]

logger = logging.getLogger(__name__)

PII_LABELS = ["person", "street address", "city", "email address", "phone number"]

TEXT_KEYS: frozenset[str] = frozenset(
    {
        # free text a person wrote or the desk sent
        "text",
        "heard",
        "shop_wrote",
        "raw_text",
        "message",
        "body",
        "reply",
        "explanation",
        "notes",
        "caption",
        # who and where
        "shop",
        "shop_name",
        "sender_name",
        "owner_name",
        "contact_name",
        "address",
        "area",
    }
)
"""Keys whose strings also go to the PII model. Product ``name`` fields are left out on purpose:
on a bare product name ("Zed Black 3 in 1 Agarbatti") the model tagged brands as people and
places, while on whole messages it left brands alone. Numbers and ids are masked everywhere."""

_MODEL_LABELS = {
    "person": "PERSON",
    "street address": "ADDRESS",
    "city": "ADDRESS",
    "email address": "EMAIL",
    "phone number": "PHONE",
}

# 10-digit mobile (first digit 6-9) with an optional +91 / 91 / 0 prefix; single spaces or
# dashes may sit between digits.
_MOBILE_RE = re.compile(r"(?<!\d)(?:(?:\+91|91|0)[ -]?)?[6-9]\d(?:[ -]?\d){8}(?!\d)")
_WA_ID_RE = re.compile(r"(?<!\d)91\d{10}(?!\d)")
_HANDLE_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*")
_TOKEN_RE = re.compile(r"\[(?:PERSON|ADDRESS|PHONE|UPI|EMAIL)\]")
# Whole-string ids: TD-7K3P, NDL-MAGGI-MASALA-70, C007. These skip the model.
_ID_RE = re.compile(r"TD-[A-Z0-9]+|C\d+|[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+")

_Span = tuple[int, int, str]


def _merge(spans: list[_Span]) -> list[_Span]:
    """Merge overlapping spans; the longest span in a group decides the label."""
    merged: list[list[Any]] = []
    for start, end, label in sorted(spans):
        if merged and start < merged[-1][1]:
            group = merged[-1]
            if end - start > group[3]:
                group[2], group[3] = label, end - start
            group[1] = max(group[1], end)
        else:
            merged.append([start, end, label, end - start])
    return [(int(g[0]), int(g[1]), str(g[2])) for g in merged]


def _apply(text: str, spans: list[_Span]) -> str:
    for start, end, label in reversed(spans):
        text = f"{text[:start]}[{label}]{text[end:]}"
    return text


def _pattern_spans(text: str) -> list[_Span]:
    spans: list[_Span] = []
    for pattern in (_MOBILE_RE, _WA_ID_RE):
        spans.extend((m.start(), m.end(), "PHONE") for m in pattern.finditer(text))
    for match in _HANDLE_RE.finditer(text):
        domain = match.group().rsplit("@", 1)[1]
        spans.append((match.start(), match.end(), "EMAIL" if "." in domain else "UPI"))
    return spans


def _model_spans(text: str, finder: EntityFinder, threshold: float) -> list[_Span]:
    if not _TOKEN_RE.sub("", text).strip():
        return []
    try:
        found = finder.find(text, PII_LABELS)
    except ProviderError as exc:
        logger.warning("PII model unavailable (%s); pattern masking only", type(exc).__name__)
        return []
    protected = [(m.start(), m.end()) for m in _TOKEN_RE.finditer(text)]
    spans: list[_Span] = []
    for start, end, label, score in found:
        mask = _MODEL_LABELS.get(label)
        if mask is None or score < threshold or not 0 <= start < end <= len(text):
            continue
        if any(start < p_end and p_start < end for p_start, p_end in protected):
            continue
        spans.append((start, end, mask))
    return spans


def redact_text(
    text: str, finder: EntityFinder | None, *, threshold: float = 0.5
) -> tuple[str, list[str]]:
    """The text with personal data masked, and the sorted mask labels this call used.

    Patterns run first and always. ``finder`` (or ``None``) then adds names and places for spans
    scoring at or above ``threshold``. A ``ProviderError`` from the finder is logged and ignored.
    """
    pattern = _merge(_pattern_spans(text))
    masked = _apply(text, pattern)
    labels = {label for _, _, label in pattern}
    if finder is not None:
        model = _merge(_model_spans(masked, finder, threshold))
        masked = _apply(masked, model)
        labels.update(label for _, _, label in model)
    return masked, sorted(labels)


class _CachedFinder:
    """One call's view of a finder: one request per distinct text, none after a failure."""

    def __init__(self, finder: EntityFinder) -> None:
        self._finder = finder
        self._cache: dict[tuple[str, tuple[str, ...]], list[tuple[int, int, str, float]]] = {}
        self._down = False

    def find(self, text: str, labels: list[str]) -> list[tuple[int, int, str, float]]:
        key = (text, tuple(labels))
        if key in self._cache:
            return self._cache[key]
        if self._down:
            return []
        try:
            spans = self._finder.find(text, labels)
        except ProviderError:
            self._down = True
            raise
        self._cache[key] = spans
        return spans


def redact_json(
    value: Any,
    finder: EntityFinder | None,
    *,
    text_keys: Collection[str] = TEXT_KEYS,
) -> Any:
    """A new structure with every string pattern-masked and free-text strings model-masked.

    Model masking applies only to strings under a key in ``text_keys`` (a list inherits the
    key of its parent). Ids, amounts, dates, numbers, booleans and ``None`` are unchanged. The
    input is never modified.
    """
    keys = {key.lower() for key in text_keys}
    cached = _CachedFinder(finder) if finder is not None else None

    def walk(node: Any, use_model: bool) -> Any:
        if isinstance(node, dict):
            return {key: walk(item, str(key).lower() in keys) for key, item in node.items()}
        if isinstance(node, list | tuple):
            return [walk(item, use_model) for item in node]
        if isinstance(node, str):
            model = cached if use_model and not _ID_RE.fullmatch(node.strip()) else None
            return redact_text(node, model)[0]
        return node

    return walk(value, False)
