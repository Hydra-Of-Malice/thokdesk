"""Route released messages and use registered WhatsApp templates for owner approval alerts."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from thokdesk.channels.twilio_client import TwilioClient
from thokdesk.channels.webchat import WebChatChannel
from thokdesk.channels.whatsapp import (
    ERR_OUTSIDE_WINDOW,
    DeliveryFailure,
    OutsideWindowError,
    WhatsAppClient,
)
from thokdesk.config import Settings
from thokdesk.domain.messages import OutboundMessage
from thokdesk.orders import Store

log = logging.getLogger(__name__)
_OWNER_WINDOW = timedelta(hours=24)
_DELIVERY_TTL = timedelta(days=2)


class Outbox:
    """Deliver through WhatsApp when configured, or use the web chat."""

    def __init__(
        self,
        webchat: WebChatChannel,
        whatsapp: WhatsAppClient | TwilioClient | None,
        *,
        settings: Settings,
        store: Store,
    ) -> None:
        """Wire the channels and the durable owner notification records."""
        self.webchat = webchat
        self.whatsapp = whatsapp
        self._settings = settings
        self._store = store
        self._owner_delivery_lock = threading.Lock()

    @property
    def whatsapp_enabled(self) -> bool:
        """True if a WhatsApp client is configured."""
        return self.whatsapp is not None

    def _template_client(self, recipient: str) -> WhatsAppClient | None:
        client = self.whatsapp
        if (
            self._settings.whatsapp_provider == "meta"
            and isinstance(client, WhatsAppClient)
            and recipient
            and recipient == self._settings.owner_wa_id
            and self._settings.whatsapp_owner_template
            and self._settings.whatsapp_owner_template_lang
        ):
            return client
        return None

    def send(
        self, message: OutboundMessage, channel: str, *, now: datetime, owner: bool = False
    ) -> str:
        """Send a released message and return its channel-specific id."""
        if channel == "whatsapp":
            if self.whatsapp is not None:
                if (
                    owner
                    and message.kind == "owner_card"
                    and message.order_id is not None
                    and message.order_version is not None
                    and (client := self._template_client(message.to)) is not None
                ):
                    return self._send_owner_card(
                        client, message, message.order_id, message.order_version, now
                    )
                return self.whatsapp.send(message)
            log.warning("WhatsApp is not configured; delivering to the web chat instead")
        return self.webchat.send(message)

    def _send_owner_card(
        self,
        client: WhatsAppClient,
        message: OutboundMessage,
        order_id: str,
        order_version: int,
        now: datetime,
    ) -> str:
        last_inbound = self._store.latest_whatsapp_inbound(message.to, since=now - _OWNER_WINDOW)
        if last_inbound is None or now - last_inbound >= _OWNER_WINDOW:
            return self._send_template(client, message.to, order_id)

        # A very fast callback must wait until the returned WhatsApp id is recorded.
        with self._owner_delivery_lock:
            try:
                message_id = client.send(message)
            except OutsideWindowError:
                return self._send_template(client, message.to, order_id)
            self._store.track_owner_approval_delivery(
                message_id, order_id, order_version, ttl=_DELIVERY_TTL
            )
        return message_id

    def recover_owner_delivery(self, failure: DeliveryFailure) -> None:
        """Use the template after an asynchronous 131047 for a still-current owner card."""
        client = self._template_client(failure.recipient_id)
        if client is None or failure.code != ERR_OUTSIDE_WINDOW:
            return
        with self._owner_delivery_lock:
            delivery = self._store.take_owner_approval_delivery(failure.message_id)
        if delivery is None:
            return
        order_id, version = delivery
        order = self._store.get_order(order_id)
        if order is None or order.version != version:
            return
        try:
            self._send_template(client, failure.recipient_id, order_id)
        except Exception as exc:
            log.warning("WhatsApp owner template delivery failed: %s", exc)
            self._store.append_audit(
                "delivery_failed",
                {
                    "channel": "whatsapp",
                    "kind": "owner_template",
                    "error": str(exc),
                    "code": getattr(exc, "code", None),
                },
                order_id=order_id,
            )

    def _send_template(self, client: WhatsAppClient, recipient: str, order_id: str) -> str:
        message_id = client.send_template(
            recipient,
            self._settings.whatsapp_owner_template,
            self._settings.whatsapp_owner_template_lang,
            [{"type": "body", "parameters": [{"type": "text", "text": order_id}]}],
        )
        self._store.append_audit(
            "owner_template_sent",
            {"template": self._settings.whatsapp_owner_template},
            order_id=order_id,
        )
        return message_id
