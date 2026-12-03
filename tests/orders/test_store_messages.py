"""Idempotent message claims: webhook retries never produce a second effect."""

from __future__ import annotations

import threading

from thokdesk.orders import Store


def test_first_claim_wins_and_retries_are_refused(store: Store) -> None:
    assert store.claim_message("wamid.HBgM001") is True
    assert store.claim_message("wamid.HBgM001") is False
    assert store.claim_message("wamid.HBgM001") is False
    assert store.claim_message("wamid.HBgM002") is True


def test_concurrent_retries_of_one_message_claim_it_once(file_store: Store) -> None:
    workers = 16
    barrier = threading.Barrier(workers)
    results: list[bool] = []
    lock = threading.Lock()

    def claim() -> None:
        barrier.wait()
        won = file_store.claim_message("wamid.RETRY")
        with lock:
            results.append(won)

    threads = [threading.Thread(target=claim) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results) == [False] * (workers - 1) + [True]
