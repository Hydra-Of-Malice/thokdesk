"""Channels: the WhatsApp Cloud API, the demo web chat, and signed reply buttons.

See ``README.md`` in this package for the button format and the webhook rules.
"""

from thokdesk.channels.base import Channel
from thokdesk.channels.buttons import ButtonAction, sign_button, verify_button
from thokdesk.channels.webchat import ChatEntry, WebChatChannel
from thokdesk.channels.whatsapp import (
    DeliveryFailure,
    OutsideWindowError,
    RecipientNotAllowedError,
    WhatsAppClient,
    WhatsAppError,
    delivery_failures,
    parse_webhook,
    verify_signature,
)

__all__ = [
    "ButtonAction",
    "Channel",
    "ChatEntry",
    "DeliveryFailure",
    "OutsideWindowError",
    "RecipientNotAllowedError",
    "WebChatChannel",
    "WhatsAppClient",
    "WhatsAppError",
    "delivery_failures",
    "parse_webhook",
    "sign_button",
    "verify_button",
    "verify_signature",
]
