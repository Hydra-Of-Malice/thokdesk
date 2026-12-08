"""A small synchronous client for the WhatsApp Cloud API (Graph API) built on httpx.

It sends text, interactive reply buttons and voice notes, downloads inbound media at once
(media URLs expire after 5 minutes) and marks messages as read. Temporary failures (HTTP 429,
5xx, network errors and Meta's throttling codes) are retried with exponential backoff. Two
errors that commonly break a live demo get their own exception types with a clear fix:

* ``131030`` - the test number may only message its allow-listed recipients;
* ``131047`` - more than 24 hours since the user last wrote, so free-form messages are refused.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from thokdesk.domain.messages import Button, OutboundMessage

if TYPE_CHECKING:
    from thokdesk.config import Settings

log = logging.getLogger(__name__)

GRAPH_BASE_URL = "https://graph.facebook.com"
MAX_BUTTONS = 3
MAX_BUTTON_TITLE_CHARS = 20
MAX_BODY_CHARS = 1024
MAX_TEXT_CHARS = 4096
ERR_RECIPIENT_NOT_ALLOWED = 131030
ERR_OUTSIDE_WINDOW = 131047
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_RETRYABLE_CODES = frozenset({4, 80007, 130429, 131000, 131016, 131056})
_MAX_RETRY_AFTER_S = 30.0
_WABA_FIELDS = ("status", "account_review_status", "business_verification_status")
_PHONE_FIELDS = ("status", "quality_rating")


class WhatsAppError(RuntimeError):
    """The Graph API refused or failed a request."""

    def __init__(self, message: str, *, status_code: int | None = None, code: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class RecipientNotAllowedError(WhatsAppError):
    """Meta error 131030: the recipient is not in the test number's allowed list."""


class OutsideWindowError(WhatsAppError):
    """Meta error 131047: the 24-hour customer-service window is closed for this user."""


class WhatsAppClient:
    """Send and receive helpers for one WhatsApp business phone number."""

    def __init__(
        self,
        access_token: str,
        phone_number_id: str,
        *,
        graph_version: str = "v23.0",
        base_url: str = GRAPH_BASE_URL,
        http: httpx.Client | None = None,
        max_retries: int = 3,
        backoff_s: float = 0.5,
        timeout_s: float = 15.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not access_token or not phone_number_id:
            raise ValueError("WhatsApp access token and phone number id are required")
        self._http = http or httpx.Client(timeout=timeout_s)
        self._owns_http = http is None
        self._base = f"{base_url.rstrip('/')}/{graph_version}"
        self._phone_number_id = phone_number_id
        self._access_token = access_token
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._max_retries = max_retries
        self._backoff_s = backoff_s
        self._sleep = sleep

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs: Any) -> WhatsAppClient | None:
        """Build a client from settings, or return ``None`` if WhatsApp is not configured."""
        if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id:
            return None
        return cls(
            settings.whatsapp_access_token,
            settings.whatsapp_phone_number_id,
            graph_version=settings.whatsapp_graph_version,
            **kwargs,
        )

    def send(self, message: OutboundMessage) -> str:
        """Send an outbound message (text or buttons, then an optional voice note).

        Returns the WhatsApp message id of the text/interactive part.
        """
        if message.buttons:
            message_id = self.send_buttons(message.to, message.text, message.buttons)
        else:
            message_id = self.send_text(message.to, message.text)
        if message.audio_path:
            self.send_audio(message.to, Path(message.audio_path).read_bytes())
        if message.document_path:
            path = Path(message.document_path)
            self.send_document(message.to, path.read_bytes(), message.document_name or path.name)
        return message_id

    def send_template(
        self, to: str, name: str, language: str, components: Sequence[dict[str, Any]]
    ) -> str:
        """Send a registered Meta template and return its WhatsApp message id."""
        return self._post_message(
            to,
            {
                "type": "template",
                "template": {
                    "name": name,
                    "language": {"code": language},
                    "components": list(components),
                },
            },
        )

    def send_text(self, to: str, text: str) -> str:
        """Send plain text, split into several messages if it exceeds 4,096 characters.

        Returns the id of the first message.
        """
        ids = [
            self._post_message(to, {"type": "text", "text": {"body": chunk, "preview_url": False}})
            for chunk in split_text(text, MAX_TEXT_CHARS)
        ]
        return ids[0]

    def send_buttons(self, to: str, body: str, buttons: Sequence[Button]) -> str:
        """Send an interactive message with up to 3 reply buttons (titles cut to 20 characters).

        A body longer than 1,024 characters is sent as plain text first, followed by the
        buttons under a short pointer, so no line of an order summary is ever cut off.
        """
        if len(buttons) > MAX_BUTTONS:
            log.warning("%d buttons requested; WhatsApp allows %d", len(buttons), MAX_BUTTONS)
        chosen = list(buttons[:MAX_BUTTONS])
        if not chosen:
            return self.send_text(to, body)
        if len(body) > MAX_BODY_CHARS:
            self.send_text(to, body)
            body = "👇"
        titles = button_titles([b.title for b in chosen])
        interactive = {
            "type": "button",
            "body": {"text": body},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": b.id, "title": title}}
                    for b, title in zip(chosen, titles, strict=True)
                ]
            },
        }
        return self._post_message(to, {"type": "interactive", "interactive": interactive})

    def upload_media(self, data: bytes, mime_type: str, filename: str) -> str:
        """Upload media to WhatsApp and return its media id (valid for 30 days)."""
        response = self._request(
            "POST",
            f"{self._base}/{self._phone_number_id}/media",
            data={"messaging_product": "whatsapp", "type": mime_type},
            files={"file": (filename, data, mime_type)},
        )
        return str(response.json()["id"])

    def send_audio(self, to: str, audio: bytes, *, mime_type: str = "audio/ogg") -> str:
        """Upload OGG/Opus mono audio and send it as a voice note (``voice: true``)."""
        media_id = self.upload_media(audio, mime_type, "reply.ogg")
        return self._post_message(to, {"type": "audio", "audio": {"id": media_id, "voice": True}})

    def send_document(
        self, to: str, data: bytes, filename: str, *, mime_type: str = "application/pdf"
    ) -> str:
        """Upload a document (the invoice PDF) and send it with its file name."""
        media_id = self.upload_media(data, mime_type, filename)
        return self._post_message(
            to, {"type": "document", "document": {"id": media_id, "filename": filename}}
        )

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        """Download inbound media now. Returns ``(bytes, mime_type)``.

        The URL from ``GET /{media_id}`` expires after 5 minutes, so on a 404 a fresh URL is
        requested once before giving up.
        """
        for attempt in range(2):
            meta = self._request("GET", f"{self._base}/{media_id}").json()
            mime_type = str(meta.get("mime_type") or "application/octet-stream")
            if not meta.get("url"):
                raise WhatsAppError(f"no download URL for media {media_id}")
            try:
                return self._request("GET", str(meta["url"])).content, mime_type
            except WhatsAppError as exc:
                if exc.status_code != 404 or attempt == 1:
                    raise
                log.info("media URL for %s expired; requesting a fresh one", media_id)
        raise WhatsAppError(f"could not download media {media_id}")  # pragma: no cover

    def mark_read(self, message_id: str, *, typing: bool = False) -> None:
        """Mark an inbound message as read (blue ticks), optionally showing a typing indicator."""
        payload: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
        }
        if typing:
            payload["typing_indicator"] = {"type": "text"}
        self._request("POST", f"{self._base}/{self._phone_number_id}/messages", json=payload)

    def health(self, waba_id: str, app_id: str) -> dict[str, Any]:
        """Summarize account health, phone health and the app's WABA subscription.

        A restriction on either entity takes precedence over available sending.
        """
        waba = self._management_request(
            "GET", waba_id, fields=",".join((*_WABA_FIELDS, "health_status"))
        )
        phone = self._management_request(
            "GET", self._phone_number_id, fields=",".join((*_PHONE_FIELDS, "health_status"))
        )
        health = [record.get("health_status") or {} for record in (waba, phone)]
        states = [record.get("can_send_message") for record in health]
        can_send = next(
            (state for state in ("BLOCKED", "LIMITED") if state in states),
            states[1] or states[0],
        )
        errors = []
        for record in health:
            for entity in record.get("entities") or []:
                for error in entity.get("errors") or []:
                    issue = {
                        "entity": entity.get("entity_type"),
                        "code": error.get("error_code"),
                        "description": self._redact_token(error.get("error_description")),
                        "solution": self._redact_token(error.get("possible_solution")),
                    }
                    if issue not in errors:
                        errors.append(issue)
        return {
            "configured": True,
            "can_send_message": can_send,
            "errors": errors,
            "app_subscribed": self.is_app_subscribed(waba_id, app_id),
            "waba": {field: waba.get(field) for field in _WABA_FIELDS},
            "phone_number": {field: phone.get(field) for field in _PHONE_FIELDS},
        }

    def is_app_subscribed(self, waba_id: str, app_id: str) -> bool:
        """Check the WABA's subscribed apps, following Graph's pagination cursor."""
        params: dict[str, str] = {}
        seen = set()
        while True:
            page = self._management_request("GET", f"{waba_id}/subscribed_apps", **params)
            for app in page.get("data") or []:
                info = app.get("whatsapp_business_api_data") or app
                if app_id and str(info.get("id", "")) == app_id:
                    return True
            paging = page.get("paging") or {}
            if not paging.get("next") or not app_id:
                return False
            cursor = (paging.get("cursors") or {}).get("after")
            if not cursor or cursor in seen:
                raise WhatsAppError("Graph returned an invalid subscribed_apps cursor")
            seen.add(cursor)
            params["after"] = cursor

    def subscribe(self, waba_id: str) -> None:
        """Subscribe the app associated with the access token to the WABA's webhooks."""
        result = self._management_request("POST", f"{waba_id}/subscribed_apps")
        if result.get("success") is not True:
            raise WhatsAppError("Meta did not confirm the WABA subscription")

    def _management_request(self, method: str, path: str, **params: str) -> dict[str, Any]:
        try:
            response = self._request(method, f"{self._base}/{path}", params=params)
        except WhatsAppError as exc:
            raise WhatsAppError(
                self._redact_token(str(exc)), status_code=exc.status_code, code=exc.code
            ) from None
        try:
            result = response.json()
        except ValueError:
            raise WhatsAppError("Graph returned invalid JSON") from None
        if not isinstance(result, dict):
            raise WhatsAppError("Graph returned an unexpected response")
        return result

    def _redact_token(self, text: str | None) -> str | None:
        return text.replace(self._access_token, "[redacted]") if text else text

    def close(self) -> None:
        """Close the underlying HTTP client if this instance created it."""
        if self._owns_http:
            self._http.close()

    def _post_message(self, to: str, content: dict[str, Any]) -> str:
        payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
        payload.update(content)
        response = self._request(
            "POST", f"{self._base}/{self._phone_number_id}/messages", json=payload
        )
        return str(response.json()["messages"][0]["id"])

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(self._max_retries + 1):
            last = attempt == self._max_retries
            try:
                response = self._http.request(method, url, headers=self._headers, **kwargs)
            except httpx.TransportError as exc:
                if last:
                    raise WhatsAppError(f"network error calling WhatsApp: {exc}") from exc
                self._wait(attempt, None)
                continue
            if response.is_success:
                return response
            error = error_from_response(response)
            retryable = response.status_code in _RETRYABLE_STATUS or error.code in _RETRYABLE_CODES
            if not retryable or last:
                raise error
            log.warning(
                "WhatsApp %s (code %s); retry %d", response.status_code, error.code, attempt + 1
            )
            self._wait(attempt, response.headers.get("Retry-After"))
        raise WhatsAppError("retries exhausted")  # pragma: no cover

    def _wait(self, attempt: int, retry_after: str | None) -> None:
        delay = self._backoff_s * (2**attempt)
        if retry_after and retry_after.isdigit():
            delay = max(delay, min(float(retry_after), _MAX_RETRY_AFTER_S))
        self._sleep(delay)


def whatsapp_health(client: WhatsAppClient | None, settings: Settings) -> dict[str, Any]:
    """Shared health response for the HTTP API and command line."""
    if client is None or not settings.whatsapp_business_account_id:
        return {"configured": False}
    return client.health(settings.whatsapp_business_account_id, settings.whatsapp_app_id)


def error_from_response(response: httpx.Response) -> WhatsAppError:
    """Turn a Graph API error response into the most specific ``WhatsAppError`` subclass."""
    try:
        error = response.json().get("error") or {}
    except ValueError:
        error = {}
    code = error.get("code") if isinstance(error.get("code"), int) else None
    details = (error.get("error_data") or {}).get("details") or error.get("message") or ""
    status = response.status_code
    if code == ERR_RECIPIENT_NOT_ALLOWED:
        return RecipientNotAllowedError(
            "Recipient is not in the test number's allowed list (Meta error 131030). Add and "
            "verify the phone under WhatsApp > API Setup, or use the web chat.",
            status_code=status,
            code=code,
        )
    if code == ERR_OUTSIDE_WINDOW:
        return OutsideWindowError(
            "The 24-hour customer-service window is closed for this user (Meta error 131047). "
            "Ask them to send 'hi' first, or use an approved template.",
            status_code=status,
            code=code,
        )
    return WhatsAppError(
        f"WhatsApp API error {status} (code {code}): {details or response.text[:200]}",
        status_code=status,
        code=code,
    )


def split_text(text: str, limit: int) -> list[str]:
    """Split ``text`` into chunks of at most ``limit`` characters, preferring line breaks."""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            chunks.append(current)
            current = ""
        current += line
    if current:
        chunks.append(current)
    return [c for c in chunks if c.strip()] or [text[:limit]]


def button_titles(titles: Sequence[str]) -> list[str]:
    """Cut titles to WhatsApp's 20-character limit and make them unique (it rejects repeats)."""
    out: list[str] = []
    for raw in titles:
        title = " ".join(raw.split()) or "Option"
        if len(title) > MAX_BUTTON_TITLE_CHARS:
            title = title[: MAX_BUTTON_TITLE_CHARS - 1].rstrip() + "…"
        candidate, n = title, 2
        while candidate in out:
            suffix = f" {n}"
            candidate = title[: MAX_BUTTON_TITLE_CHARS - len(suffix)].rstrip() + suffix
            n += 1
        out.append(candidate)
    return out
