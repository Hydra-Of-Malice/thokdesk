"""Signed button ids: round trip, tampering, wrong secret, staleness and limits."""

from __future__ import annotations

import pytest

from thokdesk.channels.buttons import MAX_PAYLOAD_CHARS, ButtonAction, sign_button, verify_button

SECRET = b"test-button-secret"


def test_round_trip() -> None:
    payload = sign_button("TD-1A2B3C4D", 3, "confirm", SECRET)
    action = verify_button(payload, SECRET)
    assert action == ButtonAction("TD-1A2B3C4D", 3, "confirm", action.nonce)
    assert payload.startswith("o:TD-1A2B3C4D:3:confirm:")
    assert len(payload) <= MAX_PAYLOAD_CHARS


def test_nonce_makes_every_payload_unique() -> None:
    first = sign_button("TD-1", 1, "approve", SECRET)
    second = sign_button("TD-1", 1, "approve", SECRET)
    assert first != second
    assert verify_button(first, SECRET) is not None
    assert verify_button(second, SECRET) is not None


def test_order_id_with_colons_still_verifies() -> None:
    action = verify_button(sign_button("shop:42:order", 7, "pick.1.0", SECRET), SECRET)
    assert action is not None
    assert (action.order_id, action.version, action.action) == ("shop:42:order", 7, "pick.1.0")


@pytest.mark.parametrize(
    ("old", "new"),
    [(":3:", ":4:"), (":confirm:", ":approve:"), ("TD-1A2B3C4D", "TD-1A2B3C4E")],
)
def test_tampered_fields_are_rejected(old: str, new: str) -> None:
    payload = sign_button("TD-1A2B3C4D", 3, "confirm", SECRET)
    assert verify_button(payload.replace(old, new, 1), SECRET) is None


def test_tampered_mac_is_rejected() -> None:
    payload = sign_button("TD-1", 1, "confirm", SECRET)
    flipped = payload[:-1] + ("A" if payload[-1] != "A" else "B")
    assert verify_button(flipped, SECRET) is None


def test_wrong_secret_is_rejected() -> None:
    payload = sign_button("TD-1", 1, "confirm", SECRET)
    assert verify_button(payload, b"another-secret") is None
    assert verify_button(payload, b"") is None


@pytest.mark.parametrize(
    "payload",
    ["", "confirm", "o:", "x:TD-1:1:confirm:n:m", "o:TD-1:one:confirm:n:m", "o:a:b", "o" * 300],
)
def test_malformed_payloads_are_rejected(payload: str) -> None:
    assert verify_button(payload, SECRET) is None


def test_stale_version_is_detected() -> None:
    action = verify_button(sign_button("TD-1", 2, "confirm", SECRET), SECRET)
    assert action is not None
    assert action.is_current("TD-1", 2)
    assert not action.is_current("TD-1", 3)  # the order was edited after the summary was sent
    assert not action.is_current("TD-2", 2)  # a button from another order


@pytest.mark.parametrize("action", ["", "has:colon", "has space", "x" * 49])
def test_invalid_actions_raise(action: str) -> None:
    with pytest.raises(ValueError):
        sign_button("TD-1", 1, action, SECRET)


def test_empty_secret_or_long_order_id_raise() -> None:
    with pytest.raises(ValueError):
        sign_button("TD-1", 1, "confirm", b"")
    with pytest.raises(ValueError):
        sign_button("X" * 250, 1, "confirm", SECRET)
