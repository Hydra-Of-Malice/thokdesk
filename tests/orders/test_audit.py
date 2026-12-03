"""The hash-chained audit log detects tampering."""

from __future__ import annotations

import hashlib
import itertools
import json
import threading
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Executable, delete, insert, update

from tests.orders.factories import Clock
from thokdesk.domain import OrderStatus, ReasonCode
from thokdesk.orders import Store
from thokdesk.orders.audit import GENESIS_HASH, canonical_json, entry_hash
from thokdesk.orders.tables import audit_log


def _fill(store: Store, clock: Clock) -> list[str]:
    hashes = []
    for i, event in enumerate(["order.received", "rules.decided", "owner.approved"]):
        hashes.append(store.append_audit(event, {"step": i, "actor": "test"}, order_id="O-1"))
        clock.advance(seconds=1)
    hashes.append(store.append_audit("kill_switch.on", {"by": "owner"}))
    return hashes


def _tamper(store: Store, statement: Executable) -> None:
    with store._engine.begin() as conn:  # deliberate raw access to simulate an attacker
        conn.execute(statement)


def test_entries_chain_from_genesis(store: Store, clock: Clock) -> None:
    hashes = _fill(store, clock)
    entries = store.audit_log()
    assert [e["hash"] for e in entries] == hashes
    assert entries[0]["prev_hash"] == GENESIS_HASH
    assert all(e["prev_hash"] == prev["hash"] for prev, e in itertools.pairwise(entries))
    assert store.verify_audit_chain()


def test_hash_is_sha256_of_prev_hash_plus_canonical_json(store: Store, clock: Clock) -> None:
    digest = store.append_audit("x", {"b": 2, "a": "हाँ"}, order_id="O-9")
    (entry,) = store.audit_log()
    body = canonical_json(
        {
            "created_at": entry["created_at"],
            "event": "x",
            "order_id": "O-9",
            "payload": {"a": "हाँ", "b": 2},
        }
    )
    assert digest == hashlib.sha256((GENESIS_HASH + body).encode()).hexdigest()
    assert digest == entry_hash(GENESIS_HASH, entry["created_at"], "x", "O-9", entry["payload"])


def test_filter_by_order(store: Store, clock: Clock) -> None:
    _fill(store, clock)
    assert [e["event"] for e in store.audit_log("O-1")] == [
        "order.received",
        "rules.decided",
        "owner.approved",
    ]
    assert store.audit_log("O-404") == []


def test_payloads_accept_domain_values(store: Store) -> None:
    store.append_audit(
        "rules.decided",
        {
            "status": OrderStatus.HELD,
            "codes": [ReasonCode.OVERDUE_INVOICE],
            "on": date(2026, 12, 3),
            "qty": Decimal("2.5"),
        },
    )
    (entry,) = store.audit_log()
    assert entry["payload"] == {
        "status": "held",
        "codes": ["overdue_invoice"],
        "on": "2026-12-03",
        "qty": "2.5",
    }
    assert store.verify_audit_chain()


def test_editing_a_payload_is_detected(store: Store, clock: Clock) -> None:
    _fill(store, clock)
    forged = json.dumps({"step": 1, "actor": "owner"}, separators=(",", ":"), sort_keys=True)
    _tamper(store, update(audit_log).where(audit_log.c.seq == 2).values(payload=forged))
    assert not store.verify_audit_chain()


@pytest.mark.parametrize(
    "values",
    [
        {"event": "owner.rejected"},
        {"order_id": "O-2"},
        {"created_at": "2026-12-01T00:00:00.000000+00:00"},
    ],
)
def test_editing_any_field_is_detected(store: Store, clock: Clock, values: dict[str, str]) -> None:
    _fill(store, clock)
    _tamper(store, update(audit_log).where(audit_log.c.seq == 1).values(**values))
    assert not store.verify_audit_chain()


def test_rehashing_one_entry_breaks_the_next_link(store: Store, clock: Clock) -> None:
    _fill(store, clock)
    (first, *_rest) = store.audit_log()
    payload = {"step": 0, "actor": "intruder"}
    new_hash = entry_hash(first["prev_hash"], first["created_at"], first["event"], "O-1", payload)
    _tamper(
        store,
        update(audit_log)
        .where(audit_log.c.seq == 1)
        .values(payload=canonical_json(payload), hash=new_hash),
    )
    assert not store.verify_audit_chain()


def test_deleting_a_middle_entry_is_detected(store: Store, clock: Clock) -> None:
    _fill(store, clock)
    _tamper(store, delete(audit_log).where(audit_log.c.seq == 2))
    assert not store.verify_audit_chain()


def test_inserting_an_unlinked_entry_is_detected(store: Store, clock: Clock) -> None:
    _fill(store, clock)
    created = store.audit_log()[-1]["created_at"]
    forged_prev = "f" * 64  # well-formed, self-consistent, but not linked to the real head
    _tamper(
        store,
        insert(audit_log).values(
            created_at=created,
            event="owner.approved",
            order_id="O-1",
            payload="{}",
            prev_hash=forged_prev,
            hash=entry_hash(forged_prev, created, "owner.approved", "O-1", {}),
        ),
    )
    assert not store.verify_audit_chain()


def test_empty_log_verifies(store: Store) -> None:
    assert store.verify_audit_chain()


def test_concurrent_writers_keep_one_linear_chain(file_store: Store) -> None:
    workers = 12
    barrier = threading.Barrier(workers)

    def write(i: int) -> None:
        barrier.wait()
        file_store.append_audit("worker.event", {"i": i})

    threads = [threading.Thread(target=write, args=(i,)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    entries = file_store.audit_log()
    assert len(entries) == workers
    assert sorted(e["payload"]["i"] for e in entries) == list(range(workers))
    assert file_store.verify_audit_chain()
