"""Request ids, access logging and JSON log lines.

Every HTTP request gets an id: the caller's ``X-Request-ID`` if it is a sane token, otherwise a
new one. It is echoed in the response header and attached to every log record written while the
request runs, so one id ties together the access line, pipeline logs and errors. With
``thokdesk serve --log-format json`` (or ``THOKDESK_LOG_FORMAT=json``) each record is one JSON
object per line, which Render's log search and most log drains parse directly.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "thokdesk_request_id", default=None
)
_ACCESS = logging.getLogger("thokdesk.access")
_VALID_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_QUIET_PATHS = frozenset({"/health"})
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def safe_for_log(text: str, limit: int = 300) -> str:
    """``text`` with control characters (newlines included) escaped and length capped, so a
    crafted URL cannot forge extra log lines."""
    escaped = _CONTROL.sub(lambda m: f"\\x{ord(m.group()):02x}", text)
    return escaped if len(escaped) <= limit else escaped[:limit] + "..."


class RequestIdFilter(logging.Filter):
    """Adds ``record.request_id`` (or ``-``) to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Attach the current request id; never drops a record."""
        record.request_id = request_id_var.get() or "-"
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per record: time, level, logger, message, request id, extras."""

    _STANDARD = frozenset(vars(logging.makeLogRecord({})).keys()) | {"message", "request_id"}

    def format(self, record: logging.LogRecord) -> str:
        """Serialise ``record``."""
        body: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
        }
        for key, value in vars(record).items():
            if key not in self._STANDARD and not key.startswith("_"):
                body[key] = value
        if record.exc_info:
            body["exc"] = self.formatException(record.exc_info)
        return json.dumps(body, ensure_ascii=False, default=str)


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    """Set up the root logger once: text or JSON lines, each with the request id."""
    handler = logging.StreamHandler()
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s")
        )
    handler.addFilter(RequestIdFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # Neo4j reports "constraint already exists" at INFO on every start; keep its warnings only.
    logging.getLogger("neo4j.notifications").setLevel(max(root.level, logging.WARNING))
    # Twilio media redirects may carry temporary credentials in the URL.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(max(root.level, logging.WARNING))


class RequestIdMiddleware:
    """ASGI middleware: request id in a context variable and ``X-Request-ID``; access log."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap ``app``."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI call."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope.get("headers") or []).get(b"x-request-id", b"").decode("latin-1")
        rid = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        started = time.perf_counter()
        status = 500

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", rid.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            path = safe_for_log(scope.get("path", ""))
            if path not in _QUIET_PATHS:
                _ACCESS.info(
                    "%s %s %s %.1fms",
                    scope.get("method"),
                    path,
                    status,
                    (time.perf_counter() - started) * 1000,
                    extra={"status": status, "path": path, "method": scope.get("method")},
                )
            request_id_var.reset(token)
