"""Signed interactive-button ids.

A WhatsApp reply-button id comes back to us verbatim when someone taps the button, so it is
treated as a capability token: it names the order, the order version it was issued for, the
action and a random nonce, and carries an HMAC-SHA256 tag over all of them.

Format (always well under WhatsApp's 256-character limit)::

    o:{order_id}:{version}:{action}:{nonce}:{mac}

``nonce`` and ``mac`` are unpadded base64url. ``mac`` is the first 16 bytes (128 bits) of
HMAC-SHA256 over everything before the last colon. A tap is honoured only if the tag verifies
*and* the version still equals the order's current version (see :meth:`ButtonAction.is_current`),
so a tap on an old, forwarded or pre-edit summary cannot act on the order.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass

PREFIX = "o"
MAX_PAYLOAD_CHARS = 256
_MAC_BYTES = 16
_NONCE_BYTES = 6
_ACTION_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,48}$")


@dataclass(frozen=True, slots=True)
class ButtonAction:
    """The verified content of a signed button id."""

    order_id: str
    version: int
    action: str
    nonce: str

    def is_current(self, order_id: str, version: int) -> bool:
        """True if this tap targets ``order_id`` at exactly ``version`` (False means stale)."""
        return self.order_id == order_id and self.version == version


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _mac(message: str, secret: bytes) -> str:
    digest = hmac.new(secret, message.encode("utf-8"), hashlib.sha256).digest()
    return _b64(digest[:_MAC_BYTES])


def sign_button(order_id: str, version: int, action: str, secret: bytes) -> str:
    """Return a signed button id for ``action`` on ``order_id`` at ``version``.

    ``action`` must be 1-48 characters from ``[A-Za-z0-9_.-]`` (no colon). Raises ``ValueError``
    for a bad action, an empty secret or order id, or a payload longer than 256 characters.
    """
    if not secret:
        raise ValueError("button secret must not be empty")
    if not order_id:
        raise ValueError("order_id must not be empty")
    if not _ACTION_RE.match(action):
        raise ValueError(f"invalid button action {action!r}")
    if version < 0:
        raise ValueError("version must be non-negative")
    nonce = _b64(secrets.token_bytes(_NONCE_BYTES))
    body = f"{PREFIX}:{order_id}:{version}:{action}:{nonce}"
    payload = f"{body}:{_mac(body, secret)}"
    if len(payload) > MAX_PAYLOAD_CHARS:
        raise ValueError("signed button id exceeds 256 characters; order_id is too long")
    return payload


def verify_button(payload: str, secret: bytes) -> ButtonAction | None:
    """Verify a tapped button id. Returns the decoded action, or ``None`` if it is malformed,
    unsigned, signed with another secret or tampered with. Uses a constant-time comparison."""
    if not payload or not secret or len(payload) > MAX_PAYLOAD_CHARS:
        return None
    prefix, sep, rest = payload.partition(":")
    if prefix != PREFIX or not sep:
        return None
    parts = rest.rsplit(":", 4)
    if len(parts) != 5:
        return None
    order_id, version_text, action, nonce, mac = parts
    body, _, _ = payload.rpartition(":")
    if not hmac.compare_digest(_mac(body, secret).encode("ascii"), mac.encode("ascii", "replace")):
        return None
    if not order_id or not version_text.isdigit() or not _ACTION_RE.match(action) or not nonce:
        return None
    return ButtonAction(order_id=order_id, version=int(version_text), action=action, nonce=nonce)
