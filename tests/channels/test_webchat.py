"""The in-memory web-chat channel."""

from __future__ import annotations

from datetime import UTC, datetime

from thokdesk.channels.webchat import WebChatChannel
from thokdesk.domain.enums import InputKind, Language
from thokdesk.domain.messages import Button, InboundMessage, OutboundMessage


def inbound(
    sender: str, kind: InputKind = InputKind.TEXT, text: str | None = "hi"
) -> InboundMessage:
    return InboundMessage(
        message_id=f"web-{sender}-{text}",
        channel="webchat",
        sender_id=sender,
        received_at=datetime.now(tz=UTC),
        kind=kind,
        text=text,
    )


def reply(to: str, text: str, buttons: list[Button] | None = None) -> OutboundMessage:
    return OutboundMessage(
        to=to,
        text=text,
        language=Language.HINGLISH,
        kind="readback",
        buttons=buttons or [],
        order_id="TD-1",
    )


def test_transcript_keeps_both_directions_in_order() -> None:
    chat = WebChatChannel()
    chat.record_inbound(inbound("shop-1"))
    message_id = chat.send(reply("shop-1", "Order mila", [Button(id="o:x", title="Haan")]))
    chat.send(reply("shop-2", "other shop"))
    entries = chat.transcript("shop-1")
    assert [e.direction for e in entries] == ["in", "out"]
    assert message_id == f"webchat-{entries[1].seq}"
    assert entries[1].buttons[0].title == "Haan"
    assert entries[1].as_dict()["buttons"] == [{"id": "o:x", "title": "Haan"}]
    assert set(chat.conversations()) == {"shop-1", "shop-2"}


def test_after_filters_and_attachment_labels() -> None:
    chat = WebChatChannel()
    first = chat.record_inbound(inbound("shop-1", InputKind.VOICE, None))
    chat.send(reply("shop-1", "Sun raha hoon"))
    newer = chat.transcript("shop-1", after=first.seq)
    assert [e.text for e in newer] == ["Sun raha hoon"]
    assert first.attachment == "🎤 Voice note"


def test_bounded_history_and_clear() -> None:
    chat = WebChatChannel(max_entries_per_conversation=3)
    for i in range(5):
        chat.send(reply("shop-1", f"m{i}"))
    assert [e.text for e in chat.transcript("shop-1")] == ["m2", "m3", "m4"]
    chat.clear("shop-1")
    assert chat.transcript("shop-1") == []
