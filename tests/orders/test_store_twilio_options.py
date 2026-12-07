"""Twilio reply numbers and signed options persist across workers on both databases."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from tests.orders.factories import Clock
from thokdesk.domain.messages import Button
from thokdesk.orders import Store

SENDER = "919999900001"
TTL = timedelta(hours=12)
BUTTON = Button(id="payload", title="Confirm")


def test_records_options_per_sender_and_prunes_expired_options(store: Store, clock: Clock) -> None:
    first = store.allocate_twilio_reply_numbers(SENDER, 1)
    store.remember_twilio_options(SENDER, first, [BUTTON], ttl=TTL)
    assert store.twilio_options(SENDER) == {"1": (BUTTON, clock.now + TTL)}
    assert store.twilio_options("919999900002") is None

    clock.advance(hours=12)
    second = store.allocate_twilio_reply_numbers(SENDER, 1)
    store.remember_twilio_options(SENDER, second, [BUTTON], ttl=TTL)
    assert store.twilio_options(SENDER) == {"2": (BUTTON, clock.now + TTL)}


def test_concurrent_menus_get_distinct_numbers_and_preserve_options(file_store: Store) -> None:
    workers = 6
    barrier = Barrier(workers)

    def send_menu(_: int) -> int:
        barrier.wait()
        number = file_store.allocate_twilio_reply_numbers(SENDER, 2)
        file_store.remember_twilio_options(SENDER, number, [BUTTON, BUTTON], ttl=TTL)
        return number

    with ThreadPoolExecutor(workers) as pool:
        assert sorted(pool.map(send_menu, range(workers))) == list(range(1, workers * 2, 2))
    options = file_store.twilio_options(SENDER)
    assert options is not None
    assert set(options) == {str(number) for number in range(1, workers * 2 + 1)}
