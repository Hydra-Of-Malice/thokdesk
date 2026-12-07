"""Send Twilio WhatsApp sandbox messages and retrieve media over authenticated HTTP."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import timedelta
from typing import TYPE_CHECKING

import httpx

from thokdesk.channels.twilio import sender_id
from thokdesk.channels.whatsapp_client import WhatsAppError, split_text
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import Button, InboundMessage, OutboundMessage

if TYPE_CHECKING:
    from thokdesk.config import Settings
    from thokdesk.orders import Store

_API_HOST = "api.twilio.com"
_MAX_BODY_CHARS = 1600
_NUMBER = re.compile(r"[0-9]+")


class TwilioClient:
    """Send WhatsApp text and numbered menus through one Twilio Sandbox account."""

    def __init__(
        self,
        account_sid: str,
        auth_token: str,
        whatsapp_from: str,
        *,
        store: Store,
        option_ttl: timedelta,
        status_callback_url: str = "",
        http: httpx.Client | None = None,
    ) -> None:
        if not account_sid or not auth_token or not sender_id(whatsapp_from):
            raise ValueError(
                "Twilio requires TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and "
                "TWILIO_WHATSAPP_FROM in whatsapp:+<number> format"
            )
        self._http = http or httpx.Client(timeout=15.0)
        self._owns_http = http is None
        self._auth = httpx.BasicAuth(account_sid, auth_token)
        self._account_path = f"/2010-04-01/Accounts/{account_sid}"
        self._messages_url = f"https://{_API_HOST}{self._account_path}/Messages.json"
        self._from = whatsapp_from
        self._status_callback_url = status_callback_url
        self._store = store
        self._option_ttl = option_ttl

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        store: Store,
        option_ttl: timedelta,
        http: httpx.Client | None = None,
    ) -> TwilioClient:
        """Build the Twilio client using the selected sandbox credentials."""
        return cls(
            settings.twilio_account_sid,
            settings.twilio_auth_token,
            settings.twilio_whatsapp_from,
            status_callback_url=settings.twilio_status_callback_url,
            store=store,
            option_ttl=option_ttl,
            http=http,
        )

    def send(self, message: OutboundMessage) -> str:
        """Send text or a numbered menu and return the SID of the first message."""
        if message.buttons:
            return self.send_buttons(message.to, message.text, message.buttons)
        return self.send_text(message.to, message.text)

    def send_text(self, to: str, text: str) -> str:
        """Send each chunk of at most 1,600 characters in order."""
        recipient = self._address(to)
        fields = {"From": self._from, "To": recipient}
        if self._status_callback_url:
            fields["StatusCallback"] = self._status_callback_url
        ids = [
            self._post_message({**fields, "Body": chunk})
            for chunk in split_text(text, _MAX_BODY_CHARS)
        ]
        return ids[0]

    def send_buttons(self, to: str, body: str, buttons: Sequence[Button]) -> str:
        """Send buttons or list choices as numbered text and remember their signed payloads."""
        if not buttons:
            return self.send_text(to, body)
        recipient = sender_id(self._address(to))
        first_number = self._store.allocate_twilio_reply_numbers(recipient, len(buttons))
        choices = [
            f"{number} to {button.title}" for number, button in enumerate(buttons, first_number)
        ]
        message_id = self.send_text(to, f"{body}\n\nReply " + ", ".join(choices))
        self._store.remember_twilio_options(recipient, first_number, buttons, ttl=self._option_ttl)
        return message_id

    def resolve_reply(self, message: InboundMessage) -> InboundMessage:
        """Turn a number or a uniquely matching option title into a shared button tap."""
        if message.kind is not InputKind.TEXT or not (reply := (message.text or "").strip()):
            return message
        options = self._store.twilio_options(message.sender_id)
        if options is None:
            return message
        if _NUMBER.fullmatch(reply):
            option = options.get(reply)
            matches = [option] if option is not None else []
        else:
            title = reply.casefold()
            matches = [
                item for item in options.values() if item[0].title.strip().casefold() == title
            ]
            if not matches:
                return message
        payload = None
        if len(matches) == 1:
            button, expires_at = matches[0]
            if message.received_at < expires_at:
                payload = button.id
        return message.model_copy(update={"kind": InputKind.BUTTON, "button_payload": payload})

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        """Download Twilio media. httpx drops auth on cross-origin redirects."""
        try:
            url = httpx.URL(media_id)
        except httpx.InvalidURL:
            raise WhatsAppError("invalid Twilio media URL") from None
        if (
            url.scheme != "https"
            or url.host != _API_HOST
            or url.port not in (None, 443)
            or url.userinfo
            or not url.path.startswith(f"{self._account_path}/Messages/")
        ):
            raise WhatsAppError("invalid Twilio media URL")
        response = self._request("GET", url, follow_redirects=True)
        mime = response.headers.get("content-type", "application/octet-stream")
        return response.content, mime.split(";", 1)[0].strip()

    def mark_read(self, message_id: str, *, typing: bool = False) -> None:
        """The sandbox transport does not send read or typing indicators."""

    def close(self) -> None:
        """Close the underlying HTTP client if this instance created it."""
        if self._owns_http:
            self._http.close()

    @staticmethod
    def _address(to: str) -> str:
        address = f"whatsapp:+{to.removeprefix('whatsapp:').removeprefix('+')}"
        if not sender_id(address):
            raise WhatsAppError("Twilio requires a recipient with a country code and phone number")
        return address

    def _post_message(self, fields: dict[str, str]) -> str:
        response = self._request("POST", self._messages_url, data=fields, follow_redirects=False)
        try:
            sid = response.json()["sid"]
        except (ValueError, KeyError, TypeError):
            raise WhatsAppError("Twilio response is missing a message SID") from None
        if not isinstance(sid, str) or not sid:
            raise WhatsAppError("Twilio response is missing a message SID")
        return sid

    def _request(self, method: str, url: str | httpx.URL, **kwargs: object) -> httpx.Response:
        try:
            response = self._http.request(method, url, auth=self._auth, **kwargs)
        except httpx.RequestError:
            raise WhatsAppError("network error calling Twilio") from None
        if response.is_success:
            return response
        try:
            code = response.json().get("code")
        except (ValueError, AttributeError):
            code = None
        status = response.status_code
        code = code if isinstance(code, int) else None
        raise WhatsAppError(
            f"Twilio API error {status} (code {code})", status_code=status, code=code
        )
