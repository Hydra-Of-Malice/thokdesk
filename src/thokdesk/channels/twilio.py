"""Verify and parse Twilio WhatsApp form webhooks."""

from __future__ import annotations

import base64
import hmac
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime

from thokdesk.channels.whatsapp import DeliveryFailure
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import InboundMessage, MediaRef

_WHATSAPP_ADDRESS = re.compile(r"whatsapp:\+([1-9][0-9]{0,14})")


def sender_id(address: str) -> str:
    """Return the digits of a Twilio WhatsApp address, or an empty string if malformed."""
    match = _WHATSAPP_ADDRESS.fullmatch(address)
    return match[1] if match else ""


def verify_signature(
    url: str, params: Iterable[tuple[str, str]], signature: str, auth_token: str
) -> bool:
    """Check Twilio's base64 HMAC-SHA1 of the URL and sorted form names and values."""
    if not signature or not auth_token:
        return False
    values: dict[str, set[str]] = defaultdict(set)
    for name, value in params:
        values[name].add(value)
    signed = url + "".join(
        name + value for name in sorted(values) for value in sorted(values[name])
    )
    expected = base64.b64encode(hmac.digest(auth_token.encode(), signed.encode(), "sha1"))
    return hmac.compare_digest(expected, signature.encode())


def parse_webhook(params: Mapping[str, str]) -> InboundMessage | None:
    """Map a Twilio WhatsApp message and its first attachment to the shared inbound model."""
    sender = sender_id(params.get("From", ""))
    message_id = params.get("MessageSid")
    if not sender or not message_id:
        return None

    text = params.get("ButtonText") or params.get("Body", "")
    payload = params.get("ButtonPayload") or None
    kind = InputKind.BUTTON if payload else InputKind.TEXT
    media = None
    if not payload and _int_or_zero(params.get("NumMedia", "")) > 0:
        url = params.get("MediaUrl0")
        mime = params.get("MediaContentType0", "").split(";", 1)[0].strip().lower()
        if url and (media_kind := _media_kind(mime)) is not None:
            media = MediaRef(media_id=url, mime_type=mime)
            kind = media_kind

    return InboundMessage(
        message_id=message_id,
        sender_id=sender,
        sender_name=params.get("ProfileName") or None,
        received_at=datetime.now(UTC),
        kind=kind,
        text=text,
        media=media,
        button_payload=payload,
    )


def delivery_failure(params: Mapping[str, str]) -> DeliveryFailure | None:
    """Read failed and undelivered statuses in the same format as Meta delivery failures."""
    status = params.get("MessageStatus") or params.get("SmsStatus")
    if status not in {"failed", "undelivered"}:
        return None
    return DeliveryFailure(
        message_id=params.get("MessageSid") or params.get("SmsSid", ""),
        recipient_id=sender_id(params.get("To", "")),
        code=_int_or_zero(params.get("ErrorCode", "")) or None,
        title=params.get("ErrorMessage") or status,
    )


def _int_or_zero(value: str) -> int:
    try:
        return int(value)
    except ValueError:
        return 0


def _media_kind(mime: str) -> InputKind | None:
    if mime.startswith("audio/"):
        return InputKind.VOICE
    if mime.startswith("image/"):
        return InputKind.IMAGE
    if mime == "application/pdf":
        return InputKind.PDF
    return None
