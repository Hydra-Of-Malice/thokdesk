"""Facts about an order that later decisions depend on, kept in its hash-chained audit log.

``rules.decide`` is pure: whatever it needs beyond the order comes in through
``rules.DecisionContext``. Two such facts outlive the message that produced them, so the
pipeline records them as audit events on the order and reads them back on every re-decide:

* ``owner_override``: the owner lifted the order's credit hold. Written only by the owner's
  verified tap (``approvals``); read back as ``DecisionContext.owner_credit_override``, and by
  the approval itself (``owner_overrode``), so the credit recheck at approval honours it.
* ``readings``: both transcripts of a voice note whose readings found different lines, keyed by
  the ``thokdesk.intake`` ``alt_texts`` keys. Read back as ``DecisionContext.readings``, so the
  shop can pick one with a button (``clarify``). Stored as a list of ``[key, text]`` pairs,
  primary first: the audit log canonicalises payloads with sorted keys, so a mapping would lose
  the order the buttons are offered in.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from thokdesk.app.lazy import mod
from thokdesk.domain.enums import OrderStatus, ReasonCode
from thokdesk.domain.orders import Order

OVERRIDE_EVENT = "owner_override"
READINGS_EVENT = "readings"

_READING_CODES = frozenset({ReasonCode.ASR_DISAGREEMENT, ReasonCode.OCR_LOW_CONFIDENCE})


def record_readings(store: Any, order: Order, alt_texts: Mapping[str, str]) -> None:
    """Keep both transcripts of a disputed voice note on ``order``.

    Only when the readings disagree about the whole message (the order itself carries the
    reading code) and both transcripts are present and differ. Primary first.
    """
    if not _READING_CODES.intersection(order.reason_codes):
        return
    intake = mod("intake")
    keys = (intake.ALT_PRIMARY, intake.ALT_CROSSCHECK)
    readings = {key: alt_texts[key] for key in keys if (alt_texts.get(key) or "").strip()}
    if len(set(readings.values())) < 2:
        return
    pairs = [[key, text] for key, text in readings.items()]
    store.append_audit(READINGS_EVENT, {"readings": pairs}, order_id=order.order_id)


def owner_overrode(store: Any, order_id: str) -> bool:
    """True once the owner has lifted ``order_id``'s credit hold (an ``owner_override`` event)."""
    return _facts(store.audit_log(order_id))[0]


def latest_payload(entries: list[dict[str, Any]], event: str) -> dict[str, Any]:
    """The payload of the newest ``event`` entry in ``entries`` (empty if there is none)."""
    for entry in reversed(entries):
        payload = entry.get("payload")
        if entry.get("event") == event and isinstance(payload, dict):
            return payload
    return {}


def readings_of(store: Any, order_id: str) -> dict[str, str]:
    """The readings recorded for ``order_id`` (empty if none)."""
    return _facts(store.audit_log(order_id))[1]


def decision_facts(store: Any, order: Order) -> dict[str, Any]:
    """``DecisionContext`` keyword arguments recorded for ``order``.

    ``owner_credit_override`` is true once the owner has lifted the order's credit hold;
    ``readings`` are passed only while the order still carries a whole-message reading code.
    A new order without a reading code has nothing recorded, so the log is not read for it.
    """
    disputed = bool(_READING_CODES.intersection(order.reason_codes))
    if order.status is OrderStatus.RECEIVED and not disputed:
        return {}
    override, readings = _facts(store.audit_log(order.order_id))
    return {"owner_credit_override": override, "readings": readings if disputed else {}}


def _facts(entries: list[dict[str, Any]]) -> tuple[bool, dict[str, str]]:
    override = False
    readings: dict[str, str] = {}
    for entry in entries:
        payload = entry.get("payload")
        if entry.get("event") == OVERRIDE_EVENT:
            override = True
        elif entry.get("event") == READINGS_EVENT and isinstance(payload, dict):
            recorded = payload.get("readings")
            if isinstance(recorded, list):
                readings = {
                    str(pair[0]): str(pair[1])
                    for pair in recorded
                    if isinstance(pair, list) and len(pair) == 2
                }
    return override, readings
