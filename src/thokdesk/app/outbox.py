"""Route released outbound messages to the channel they belong on."""

from __future__ import annotations

import logging

from thokdesk.channels.base import Channel
from thokdesk.channels.webchat import WebChatChannel
from thokdesk.domain.messages import OutboundMessage

log = logging.getLogger(__name__)


class Outbox:
    """Deliver to WhatsApp when the conversation is on WhatsApp and a client is configured;
    everything else (web chat, dashboard, demo, or WhatsApp without keys) lands in the web chat."""

    def __init__(self, webchat: WebChatChannel, whatsapp: Channel | None = None) -> None:
        self.webchat = webchat
        self.whatsapp = whatsapp

    @property
    def whatsapp_enabled(self) -> bool:
        """True if a WhatsApp client is configured."""
        return self.whatsapp is not None

    def send(self, message: OutboundMessage, channel: str) -> str:
        """Send ``message`` on ``channel`` and return the channel's message id.

        WhatsApp errors (for example 131030 or 131047) propagate to the caller, which audits them.
        """
        if channel == "whatsapp":
            if self.whatsapp is not None:
                return self.whatsapp.send(message)
            log.warning("WhatsApp is not configured; delivering to the web chat instead")
        return self.webchat.send(message)
