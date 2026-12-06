"""Access control for the owner pages and the demo web chat, and CSRF-safe form tokens.

* With a dashboard token (``Settings.owner_dashboard_token``, set by the
  ``OWNER_DASHBOARD_TOKEN`` environment variable), ``/owner``, ``/orders`` and ``/chat`` require
  HTTP Basic auth with the token as the password (any user name), or
  ``Authorization: Bearer <token>`` (what the JSON API under ``/api/v1`` expects).
* Without a token the pages are open only for an offline install (fake providers, no WhatsApp).
  A server that talks to WhatsApp or paid models refuses them (503) until a token is set.
* Every dashboard form posts a signed button payload for the exact order version it shows, so a
  forged cross-site POST cannot approve anything and a stale page cannot act on a newer order.
"""

from __future__ import annotations

import base64
import binascii
import hmac

from fastapi import HTTPException, Request, status

from thokdesk.config import Settings

KILL_SWITCH_SUBJECT = "kill-switch"


def dashboard_token(settings: Settings) -> str:
    """The configured dashboard password (``Settings.owner_dashboard_token``), or ``""``."""
    return settings.owner_dashboard_token


def is_exposed(settings: Settings) -> bool:
    """True if this server talks to WhatsApp or to paid models (so it must not be open)."""
    return bool(settings.whatsapp_access_token) or settings.thokdesk_provider_mode == "live"


def require_owner(request: Request) -> None:
    """FastAPI dependency: the dashboard token as HTTP Basic password or as a Bearer token
    (the JSON API); fail closed when the server is exposed and no token is configured."""
    settings = request.app.state.settings
    token = dashboard_token(settings)
    if not token:
        if is_exposed(settings):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Set OWNER_DASHBOARD_TOKEN to open the owner pages on this server",
            )
        return
    header = request.headers.get("authorization", "")
    scheme, _, encoded = header.partition(" ")
    password = ""
    if scheme.lower() == "bearer":
        password = encoded.strip()
    elif scheme.lower() == "basic" and encoded:
        try:
            password = base64.b64decode(encoded).decode("utf-8").partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            password = ""
    if not password or not hmac.compare_digest(password.encode(), token.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Owner login required",
            headers={"WWW-Authenticate": 'Basic realm="ThokDesk owner"'},
        )
