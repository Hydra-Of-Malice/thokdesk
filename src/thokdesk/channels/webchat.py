"""In-memory web-chat channel: the WhatsApp-lookalike fallback used for demos without Meta.

It stores the same :class:`OutboundMessage` objects the WhatsApp client would send, per
conversation, so the browser can poll them. Inbound messages typed in the web chat are recorded
too, so one transcript shows both sides. Nothing is persisted; a restart clears the chat (orders
and the audit log live in the store).
"""

from __future__ import annotations

import itertools
import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import Button, InboundMessage, OutboundMessage

_ATTACHMENT_LABELS = {
    InputKind.VOICE: "🎤 Voice note",
    InputKind.IMAGE: "📷 Photo",
    InputKind.PDF: "📄 PDF",
}


@dataclass(frozen=True, slots=True)
class ChatEntry:
    """One bubble in a web-chat conversation."""

    seq: int
    conversation: str
    direction: Literal["in", "out"]
    text: str
    kind: str
    at: datetime
    buttons: tuple[Button, ...] = ()
    attachment: str | None = None
    order_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """JSON-friendly form for the polling endpoint."""
        return {
            "seq": self.seq,
            "direction": self.direction,
            "text": self.text,
            "kind": self.kind,
            "at": self.at.isoformat(),
            "buttons": [{"id": b.id, "title": b.title} for b in self.buttons],
            "attachment": self.attachment,
            "order_id": self.order_id,
        }


class WebChatChannel:
    """Thread-safe, bounded, in-memory transcripts keyed by conversation (the sender id)."""

    name = "webchat"

    def __init__(self, max_entries_per_conversation: int = 300) -> None:
        self._max = max_entries_per_conversation
        self._lock = threading.Lock()
        self._seq = itertools.count(1)
        self._conversations: dict[str, deque[ChatEntry]] = {}

    def send(self, message: OutboundMessage) -> str:
        """Append an outbound bubble to ``message.to``'s conversation; returns its id."""
        with self._lock:
            entry = ChatEntry(
                seq=next(self._seq),
                conversation=message.to,
                direction="out",
                text=message.text,
                kind=message.kind,
                at=datetime.now(tz=UTC),
                buttons=tuple(message.buttons),
                attachment="🔊 Voice reply" if message.audio_path else None,
                order_id=message.order_id,
            )
            self._append(entry)
        return f"webchat-{entry.seq}"

    def record_inbound(self, message: InboundMessage) -> ChatEntry:
        """Show what the user sent (text, button title or an attachment label)."""
        with self._lock:
            entry = ChatEntry(
                seq=next(self._seq),
                conversation=message.sender_id,
                direction="in",
                text=message.text or "",
                kind=str(message.kind),
                at=message.received_at,
                attachment=_ATTACHMENT_LABELS.get(message.kind),
            )
            self._append(entry)
        return entry

    def transcript(self, conversation: str, after: int = 0) -> list[ChatEntry]:
        """Entries of ``conversation`` with ``seq > after``, oldest first."""
        with self._lock:
            entries = self._conversations.get(conversation, ())
            return [e for e in entries if e.seq > after]

    def conversations(self) -> list[str]:
        """Conversation ids that have at least one entry."""
        with self._lock:
            return list(self._conversations)

    def clear(self, conversation: str) -> None:
        """Forget one conversation's transcript."""
        with self._lock:
            self._conversations.pop(conversation, None)

    def _append(self, entry: ChatEntry) -> None:
        queue = self._conversations.setdefault(entry.conversation, deque(maxlen=self._max))
        queue.append(entry)
