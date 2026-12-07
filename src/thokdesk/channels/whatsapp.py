"""WhatsApp Cloud API: webhook signature check and webhook parsing.

Meta posts every inbound event to one callback URL. A single POST can batch many
``entry[].changes[].value`` objects, retries can repeat a message (dedupe on its ``wamid``),
and delivery-status callbacks share the same endpoint. This module turns the raw JSON into
:class:`~thokdesk.domain.messages.InboundMessage` objects and ignores everything else.

The HTTP client for sending lives in :mod:`thokdesk.channels.whatsapp_client` and is re-exported
here so callers can use one import path.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from thokdesk.channels.whatsapp_client import (
    ERR_OUTSIDE_WINDOW,
    OutsideWindowError,
    RecipientNotAllowedError,
    WhatsAppClient,
    WhatsAppError,
)
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import InboundMessage, MediaRef

__all__ = [
    "ERR_OUTSIDE_WINDOW",
    "DeliveryFailure",
    "OutsideWindowError",
    "RecipientNotAllowedError",
    "WhatsAppClient",
    "WhatsAppError",
    "delivery_failures",
    "parse_webhook",
    "verify_signature",
]

log = logging.getLogger(__name__)

_IGNORED_TYPES = frozenset({"reaction", "system", "ephemeral", "request_welcome"})
_PDF_MIME = "application/pdf"
COUNTED_DELIVERY_STATUSES = ("sent", "delivered", "read")
DELIVERY_FAILURE_HINTS = {
    131047: "Ask the shop to send 'hi' to reopen the 24-hour window.",
    131031: "Verify the business in Meta Business Manager.",
    131030: "Add and verify the recipient on the Meta test number's allowed list.",
    131026: "Check that the number belongs to an active WhatsApp user.",
    130472: "Meta has included this number in an experiment.",
    131049: "The recipient has reached Meta's per-user marketing limit. Try again later.",
}


@dataclass(frozen=True, slots=True)
class DeliveryFailure:
    """A ``failed`` delivery status reported asynchronously by Meta (e.g. a closed 24 h window)."""

    message_id: str
    recipient_id: str
    code: int | None
    title: str
    details: str | None = None
    href: str | None = None


def verify_signature(body: bytes, signature_header: str, app_secret: str) -> bool:
    """Check Meta's ``X-Hub-Signature-256`` header (``sha256=<hex HMAC of the raw body>``).

    Fails closed: an empty secret or header, another scheme, or a mismatch returns ``False``.
    """
    if not app_secret or not signature_header:
        return False
    scheme, _, received = signature_header.strip().partition("=")
    if scheme.lower() != "sha256" or not received:
        return False
    expected = hmac.new(app_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(
        expected.encode("ascii"), received.strip().lower().encode("ascii", "replace")
    )


def _values(payload: dict[str, Any], phone_number_id: str = "") -> Iterator[dict[str, Any]]:
    """Yield each ``messages`` change value, skipping those for another number on the WABA.

    A WABA subscription delivers events for every phone number on the account; when
    ``phone_number_id`` is set, changes whose ``metadata.phone_number_id`` names a different
    number are dropped so ThokDesk never answers on, or about, a number it does not own.
    """
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            if change.get("field", "messages") != "messages":
                continue
            value = change.get("value") or {}
            target = str((value.get("metadata") or {}).get("phone_number_id") or "")
            if phone_number_id and target and target != phone_number_id:
                continue
            yield value


def parse_webhook(payload: dict[str, Any], phone_number_id: str = "") -> list[InboundMessage]:
    """Extract inbound messages from a webhook body; status callbacks are ignored.

    Handles text, audio/voice, image, document (PDF; image documents count as images),
    interactive ``button_reply``/``list_reply`` taps and template quick-reply ``button`` taps,
    plus the ``context.forwarded`` / ``context.frequently_forwarded`` flags. Types we cannot read
    (sticker, video, location, other documents, ...) come back as a ``TEXT`` message with no
    text so the pipeline can say so politely. Reactions and system notices are dropped.
    """
    messages: list[InboundMessage] = []
    for value in _values(payload, phone_number_id):
        names = _contact_names(value.get("contacts") or [])
        for raw in value.get("messages") or []:
            parsed = _parse_message(raw, names)
            if parsed is not None:
                messages.append(parsed)
    return messages


def _statuses(payload: dict[str, Any], phone_number_id: str = "") -> Iterator[dict[str, Any]]:
    for value in _values(payload, phone_number_id):
        yield from value.get("statuses") or []


def delivery_status_counts(payload: dict[str, Any], phone_number_id: str = "") -> Counter[str]:
    """Count the sent, delivered and read callbacks in a webhook batch."""
    return Counter(
        status["status"]
        for status in _statuses(payload, phone_number_id)
        if status.get("status") in COUNTED_DELIVERY_STATUSES
    )


def delivery_failures(payload: dict[str, Any], phone_number_id: str = "") -> list[DeliveryFailure]:
    """Return one failure per failed delivery status, with Meta's diagnostic text when supplied."""
    failures: list[DeliveryFailure] = []
    for status in _statuses(payload, phone_number_id):
        if status.get("status") != "failed":
            continue
        error = (status.get("errors") or [{}])[0]
        error_data = error.get("error_data") or {}
        details = error_data.get("details")
        href = error.get("href") or error_data.get("href")
        recipient = status.get("recipient_id") or status.get("recipient_user_id") or ""
        failures.append(
            DeliveryFailure(
                message_id=str(status.get("id", "")),
                recipient_id=str(recipient),
                code=_int_or_none(error.get("code")),
                title=str(error.get("title") or error.get("message") or ""),
                details=details if isinstance(details, str) else None,
                href=href if isinstance(href, str) else None,
            )
        )
    return failures


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _contact_names(contacts: list[dict[str, Any]]) -> dict[str, str]:
    names: dict[str, str] = {}
    for contact in contacts:
        name = (contact.get("profile") or {}).get("name")
        if not name:
            continue
        for key in ("wa_id", "user_id"):
            if contact.get(key):
                names[str(contact[key])] = str(name)
    return names


def _timestamp(raw: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(raw), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return datetime.now(tz=UTC)


def _media(block: dict[str, Any], default_mime: str) -> MediaRef:
    return MediaRef(
        media_id=block.get("id"),
        mime_type=block.get("mime_type") or default_mime,
        sha256=block.get("sha256"),
        filename=block.get("filename"),
    )


def _parse_message(raw: dict[str, Any], names: dict[str, str]) -> InboundMessage | None:
    """Map one ``messages[]`` item to an InboundMessage, or ``None`` if it carries no request."""
    mtype = raw.get("type", "")
    sender = raw.get("from") or raw.get("from_user_id") or raw.get("user_id")
    message_id = raw.get("id")
    if not sender or not message_id:
        log.warning("webhook message without sender or id (type=%s); skipped", mtype)
        return None
    if mtype in _IGNORED_TYPES:
        return None
    context = raw.get("context") or {}
    frequently = bool(context.get("frequently_forwarded"))
    fields: dict[str, Any] = {
        "message_id": str(message_id),
        "channel": "whatsapp",
        "sender_id": str(sender),
        "sender_name": names.get(str(sender)),
        "received_at": _timestamp(raw.get("timestamp")),
        "forwarded": bool(context.get("forwarded")) or frequently,
        "frequently_forwarded": frequently,
        "reply_to_message_id": context.get("id"),
    }
    fields.update(_content(mtype, raw))
    return InboundMessage(**fields)


def _content(mtype: str, raw: dict[str, Any]) -> dict[str, Any]:
    """The kind/text/media/button fields for one message type."""
    block = raw.get(mtype) or {}
    if mtype == "text":
        return {"kind": InputKind.TEXT, "text": block.get("body", "")}
    if mtype in ("audio", "voice"):
        return {"kind": InputKind.VOICE, "media": _media(block, "audio/ogg")}
    if mtype == "image":
        return {
            "kind": InputKind.IMAGE,
            "text": block.get("caption"),
            "media": _media(block, "image/jpeg"),
        }
    if mtype == "document":
        media = _media(block, "application/octet-stream")
        filename = (media.filename or "").lower()
        if media.mime_type == _PDF_MIME or filename.endswith(".pdf"):
            return {"kind": InputKind.PDF, "text": block.get("caption"), "media": media}
        if media.mime_type.startswith("image/"):
            return {"kind": InputKind.IMAGE, "text": block.get("caption"), "media": media}
        return {"kind": InputKind.TEXT, "text": None, "media": media}
    if mtype == "interactive":
        reply = block.get("button_reply") or block.get("list_reply")
        if reply and reply.get("id"):
            return {
                "kind": InputKind.BUTTON,
                "button_payload": str(reply["id"]),
                "text": reply.get("title"),
            }
    if mtype == "button" and block.get("payload"):
        return {
            "kind": InputKind.BUTTON,
            "button_payload": str(block["payload"]),
            "text": block.get("text"),
        }
    log.info("unsupported WhatsApp message type %r; will answer with a notice", mtype)
    return {"kind": InputKind.TEXT, "text": None}
