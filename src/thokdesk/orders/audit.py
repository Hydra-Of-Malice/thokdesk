"""Hash-chained, append-only audit log.

Each entry stores ``prev_hash`` (the previous entry's hash, or 64 zeros for the first entry) and
``hash = sha256(prev_hash + canonical_json(entry))``, where ``entry`` is
``{"created_at", "event", "order_id", "payload"}``. Changing, inserting or deleting any earlier
entry breaks every later link, which :func:`verify_entries` detects. Deleting the newest entries
is only detectable against a head hash kept elsewhere (``append_entry`` returns it).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy import Connection, insert, select
from sqlalchemy.exc import IntegrityError

from thokdesk.orders.tables import audit_log

GENESIS_HASH = "0" * 64


def canonical_json(value: Any) -> str:
    """Deterministic JSON: sorted keys, no spaces, UTF-8 text kept as is."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def entry_hash(
    prev_hash: str, created_at: str, event: str, order_id: str | None, payload: Any
) -> str:
    """The chain hash of one entry; ``payload`` must already be JSON-native."""
    body = canonical_json(
        {"created_at": created_at, "event": event, "order_id": order_id, "payload": payload}
    )
    return hashlib.sha256((prev_hash + body).encode("utf-8")).hexdigest()


def append_entry(
    conn: Connection, event: str, payload: Mapping[str, Any], order_id: str | None, at: datetime
) -> str:
    """Append one entry on top of the current head inside ``conn``'s transaction.

    Raises ``IntegrityError`` if another writer extended the same head first (``prev_hash`` is
    unique); the caller retries in a fresh transaction.
    """
    native = to_jsonable_python(dict(payload))
    head = conn.execute(select(audit_log.c.hash).order_by(audit_log.c.seq.desc()).limit(1))
    prev_hash = head.scalar() or GENESIS_HASH
    created_at = at.astimezone(UTC).isoformat(timespec="microseconds")
    digest = entry_hash(prev_hash, created_at, event, order_id, native)
    conn.execute(
        insert(audit_log).values(
            created_at=created_at,
            event=event,
            order_id=order_id,
            payload=canonical_json(native),
            prev_hash=prev_hash,
            hash=digest,
        )
    )
    return digest


def append_transaction_entry(
    conn: Connection, event: str, payload: Mapping[str, Any], order_id: str | None, at: datetime
) -> str:
    """Audit a pending write, retrying a contested chain head without replaying the write."""
    for _ in range(20):
        try:
            with conn.begin_nested():
                return append_entry(conn, event, payload, order_id, at)
        except IntegrityError:  # another PostgreSQL transaction extended the chain first
            continue
    raise RuntimeError("could not append to the audit log: too much contention")


def read_entries(
    conn: Connection,
    order_id: str | None = None,
    *,
    after: int | None = None,
    limit: int | None = None,
    events: Iterable[str] | None = None,
    before: int | None = None,
    newest_first: bool = False,
) -> list[dict[str, Any]]:
    """Read audit entries with parsed payloads, optionally filtered, bounded and limited."""
    order = audit_log.c.seq.desc() if newest_first else audit_log.c.seq
    query = select(audit_log).order_by(order)
    if order_id is not None:
        query = query.where(audit_log.c.order_id == order_id)
    if after is not None:
        query = query.where(audit_log.c.seq > after)
    if before is not None:
        query = query.where(audit_log.c.seq < before)
    if events is not None:
        query = query.where(audit_log.c.event.in_(sorted(set(events))))
    if limit is not None:
        query = query.limit(limit)
    return [
        {
            "seq": row.seq,
            "created_at": row.created_at,
            "event": row.event,
            "order_id": row.order_id,
            "payload": json.loads(row.payload),
            "prev_hash": row.prev_hash,
            "hash": row.hash,
        }
        for row in conn.execute(query)
    ]


def verify_entries(entries: Iterable[Mapping[str, Any]]) -> bool:
    """True if ``entries`` (the whole log, oldest first) form an unbroken chain from genesis."""
    expected_prev = GENESIS_HASH
    for entry in entries:
        if entry["prev_hash"] != expected_prev:
            return False
        digest = entry_hash(
            entry["prev_hash"],
            entry["created_at"],
            entry["event"],
            entry["order_id"],
            entry["payload"],
        )
        if digest != entry["hash"]:
            return False
        expected_prev = digest
    return True
