"""Access control for the owner pages and the demo web chat, and CSRF-safe form tokens.

* With a dashboard token (``Settings.owner_dashboard_token``, set by the
  ``OWNER_DASHBOARD_TOKEN`` environment variable), ``/owner``, ``/orders`` and ``/chat`` require
  HTTP Basic auth with the token as the password (any user name), or
  ``Authorization: Bearer <token>`` (what the JSON API under ``/api/v1`` expects).
* ``OWNER_LOGIN=false`` (``Settings.owner_login``) turns the login off: every owner page and
  API is open to anyone. Use it only for a public demo on synthetic data.
* Without a token the pages are open only on an offline install.
  A server that talks to WhatsApp, paid models or Neo4j refuses them (503) until a token is set.
* Every dashboard form posts a signed button payload for the exact order version it shows, so a
  forged cross-site POST cannot approve anything and a stale page cannot act on a newer order.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from thokdesk.config import Settings

KILL_SWITCH_SUBJECT = "kill-switch"
MAX_FAILED_LOGINS = 10
"""Failed owner logins allowed per client address inside ``FAILED_LOGIN_WINDOW_S``."""
FAILED_LOGIN_WINDOW_S = 300.0
MAX_FAILED_LOGINS_ALL = 100
"""Failed owner logins allowed from all addresses together inside the window."""
MAX_TRACKED_CLIENTS = 10_000


class LoginThrottle:
    """Counts failed logins per client address in a sliding window (in memory, per process)."""

    def __init__(
        self,
        limit: int = MAX_FAILED_LOGINS,
        window_s: float = FAILED_LOGIN_WINDOW_S,
        *,
        global_limit: int = MAX_FAILED_LOGINS_ALL,
        max_clients: int = MAX_TRACKED_CLIENTS,
    ):
        """``limit`` failures per client and ``global_limit`` failures from all clients per
        ``window_s`` seconds before :meth:`blocked` is True. The global cap still holds when an
        attacker rotates addresses (or forges ``X-Forwarded-For``). At most ``max_clients``
        addresses are tracked; the stalest are dropped first, so memory stays bounded."""
        self.limit = limit
        self.window_s = window_s
        self.global_limit = global_limit
        self.max_clients = max_clients
        self._failures: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()
        self._lock = threading.Lock()

    def _recent(self, client: str, now: float) -> deque[float]:
        times = self._failures.setdefault(client, deque())
        while times and now - times[0] > self.window_s:
            times.popleft()
        return times

    def _prune_all(self, now: float) -> None:
        while self._all and now - self._all[0] > self.window_s:
            self._all.popleft()

    def blocked(self, client: str) -> float:
        """Seconds until ``client`` may try again (0 when not blocked)."""
        now = time.monotonic()
        with self._lock:
            self._prune_all(now)
            if len(self._all) >= self.global_limit:
                return max(1.0, self.window_s - (now - self._all[0]))
            times = self._failures.get(client)
            if times is None:
                return 0.0
            times = self._recent(client, now)
            if len(times) < self.limit:
                return 0.0
            return max(1.0, self.window_s - (now - times[0]))

    def fail(self, client: str) -> None:
        """Record one failed login from ``client``."""
        now = time.monotonic()
        with self._lock:
            self._prune_all(now)
            self._all.append(now)
            self._recent(client, now).append(now)
            self._failures[client] = self._failures.pop(client)  # newest last
            while len(self._failures) > self.max_clients:
                self._failures.pop(next(iter(self._failures)))

    def succeed(self, client: str) -> None:
        """Forget ``client``'s failures after a good login."""
        with self._lock:
            self._failures.pop(client, None)


def _throttle(request: Request) -> LoginThrottle:
    state = request.app.state
    throttle = getattr(state, "login_throttle", None)
    if throttle is None:
        throttle = state.login_throttle = LoginThrottle()
    return throttle


def dashboard_token(settings: Settings) -> str:
    """The configured dashboard password (``Settings.owner_dashboard_token``), or ``""``."""
    return settings.owner_dashboard_token


def is_exposed(settings: Settings) -> bool:
    """True when the desk uses a live service and requires an owner token."""
    return bool(
        settings.whatsapp_provider == "twilio"
        or settings.whatsapp_access_token
        or settings.neo4j_uri
        or settings.thokdesk_provider_mode == "live"
    )


def require_owner(request: Request) -> None:
    """FastAPI dependency: the dashboard token as HTTP Basic password or as a Bearer token
    (the JSON API); fail closed when the server is exposed and no token is configured."""
    settings = request.app.state.settings
    if not settings.owner_login:
        return
    token = dashboard_token(settings)
    if not token:
        if is_exposed(settings):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Set OWNER_DASHBOARD_TOKEN to open the owner pages on this server",
            )
        return
    throttle = _throttle(request)
    client = request.client.host if request.client else "unknown"
    wait = throttle.blocked(client)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed logins; try again later",
            headers={"Retry-After": str(int(wait))},
        )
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
        if password:  # a browser's first, credential-less request is not a failed guess
            throttle.fail(client)
        # A frontend that sends a Bearer token shows its own sign-in form; the Basic challenge
        # would make the browser open its native password dialog on top of it.
        challenge = (
            {}
            if scheme.lower() == "bearer"
            else {"WWW-Authenticate": 'Basic realm="ThokDesk owner"'}
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Owner login required",
            headers=challenge,
        )
    throttle.succeed(client)
