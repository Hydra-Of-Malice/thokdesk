"""Webhook signature checks and payload parsing against hand-written Meta-shaped fixtures."""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

import pytest

from thokdesk.channels.whatsapp import (
    delivery_failures,
    delivery_status_counts,
    parse_webhook,
    verify_signature,
)
from thokdesk.domain.enums import InputKind

FIXTURES = Path(__file__).parent / "fixtures"
APP_SECRET = "test-app-secret"


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def sign(body: bytes, secret: str = APP_SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class TestVerifySignature:
    body = (FIXTURES / "text.json").read_bytes()

    def test_valid_signature(self) -> None:
        assert verify_signature(self.body, sign(self.body), APP_SECRET)

    def test_uppercase_hex_is_accepted(self) -> None:
        header = sign(self.body)
        assert verify_signature(self.body, "sha256=" + header[7:].upper(), APP_SECRET)

    def test_tampered_body(self) -> None:
        assert not verify_signature(self.body + b" ", sign(self.body), APP_SECRET)

    def test_wrong_secret(self) -> None:
        assert not verify_signature(self.body, sign(self.body, "other"), APP_SECRET)

    @pytest.mark.parametrize("header", ["", "sha256=", "sha1=abc", "abc", "sha256=zz€"])
    def test_bad_headers(self, header: str) -> None:
        assert not verify_signature(self.body, header, APP_SECRET)

    def test_empty_secret_fails_closed(self) -> None:
        assert not verify_signature(self.body, sign(self.body, ""), "")


def test_text_message() -> None:
    [msg] = parse_webhook(load("text.json"))
    assert msg.kind is InputKind.TEXT
    assert msg.message_id.startswith("wamid.")
    assert msg.sender_id == "919800000001"
    assert msg.sender_name == "Sharma Kirana"
    assert msg.text == "bhaiya 2 peti parle ji 5 wala aur 1 dabba surf 1kg"
    assert msg.channel == "whatsapp"
    assert msg.received_at.timestamp() == 1764775200
    assert not msg.forwarded


def test_forwarded_flags() -> None:
    first, second = parse_webhook(load("text_forwarded.json"))
    assert first.forwarded and not first.frequently_forwarded
    assert second.forwarded and second.frequently_forwarded


def test_voice_note() -> None:
    [msg] = parse_webhook(load("audio_voice.json"))
    assert msg.kind is InputKind.VOICE
    assert msg.media is not None
    assert msg.media.media_id == "1203456789012345"
    assert msg.media.mime_type.startswith("audio/ogg")
    assert msg.text is None


def test_image_with_caption() -> None:
    [msg] = parse_webhook(load("image.json"))
    assert msg.kind is InputKind.IMAGE
    assert msg.text == "aaj ka order"
    assert msg.media is not None and msg.media.media_id == "2203456789012345"


def test_pdf_document_and_unsupported_document() -> None:
    pdf, xlsx = parse_webhook(load("document_pdf.json"))
    assert pdf.kind is InputKind.PDF
    assert pdf.media is not None and pdf.media.filename == "PO-2026-118.pdf"
    assert xlsx.kind is InputKind.TEXT and xlsx.text is None  # answered with "can't read this"
    assert xlsx.media is not None


def test_interactive_button_reply() -> None:
    [msg] = parse_webhook(load("interactive_button.json"))
    assert msg.kind is InputKind.BUTTON
    assert msg.button_payload == "o:TD-1A2B3C4D:2:confirm:AbCdEfGh:SIGNATURE"
    assert msg.text == "Haan, sahi hai"
    assert msg.reply_to_message_id == "wamid.READBACK0001"


def test_status_callbacks_are_ignored_but_failures_reported() -> None:
    payload = load("statuses.json")
    assert parse_webhook(payload) == []
    [failure] = delivery_failures(payload)
    assert failure.code == 131047
    assert failure.recipient_id == "919800000009"
    assert failure.message_id == "wamid.OUT0002"


def test_bsuid_reactions_stickers_template_buttons_and_batches() -> None:
    messages = parse_webhook(load("misc_types.json"))
    ids = [m.message_id for m in messages]
    assert "wamid.REACTION0001" not in ids  # reactions are dropped
    by_id = {m.message_id: m for m in messages}
    bsuid = by_id["wamid.BSUID0001"]
    assert bsuid.sender_id == "IN.1234567890ABCDEF" and bsuid.sender_name == "Ravi"
    sticker = by_id["wamid.STICKER0001"]
    assert sticker.kind is InputKind.TEXT and sticker.text is None
    template = by_id["wamid.TEMPLATEBTN0001"]
    assert template.kind is InputKind.BUTTON
    assert template.button_payload.startswith("o:TD-9Z8Y7X6W:3:approve:")
    assert by_id["wamid.SECONDENTRY0001"].text == "3 ladi kurkure"  # second entry in one POST


def test_garbage_is_tolerated() -> None:
    assert parse_webhook({}) == []
    assert (
        parse_webhook({"entry": [{"changes": [{"value": {"messages": [{"type": "text"}]}}]}]}) == []
    )
    assert parse_webhook({"entry": [{"changes": [{"field": "account_update", "value": {}}]}]}) == []


class TestOtherNumbersOnTheWaba:
    """A WABA subscription delivers events for every number on the account; only ours count."""

    ours = "106540352242922"  # the phone_number_id in the fixtures

    def test_messages_for_the_configured_number_are_kept(self) -> None:
        assert parse_webhook(load("text.json"), self.ours)

    def test_messages_for_another_number_are_dropped(self) -> None:
        assert parse_webhook(load("text.json"), "999999999999999") == []

    def test_no_configured_number_keeps_everything(self) -> None:
        assert parse_webhook(load("text.json"), "") == parse_webhook(load("text.json"))

    def test_statuses_for_another_number_are_dropped(self) -> None:
        payload = load("statuses.json")
        assert delivery_failures(payload, self.ours) == delivery_failures(payload)
        assert delivery_failures(payload, "999999999999999") == []
        assert delivery_status_counts(payload, "999999999999999") == {}
