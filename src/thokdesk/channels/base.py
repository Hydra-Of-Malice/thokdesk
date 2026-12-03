"""The one interface every outbound channel implements."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from thokdesk.domain.messages import OutboundMessage


@runtime_checkable
class Channel(Protocol):
    """Something that can deliver an :class:`OutboundMessage` and return a message id."""

    def send(self, message: OutboundMessage) -> str:
        """Deliver ``message`` and return the channel's id for it."""
        ...
