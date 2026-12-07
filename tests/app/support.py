"""Helpers shared by the app tests: offline settings, inbound messages and signed webhooks."""

from __future__ import annotations

import hashlib
import hmac
import itertools
import json
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from thokdesk.config import Settings
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import Button, GateResult, InboundMessage, MediaRef

with warnings.catch_warnings():  # starlette warns that it prefers httpx2; not our concern here
    warnings.filterwarnings("ignore", message=".*httpx2.*")
    from fastapi.testclient import TestClient as WebClient  # not Test*: pytest would collect it

ROOT = Path(__file__).resolve().parents[2]
SEED_DIR = ROOT / "data" / "seed"
CHANNEL_FIXTURES = ROOT / "tests" / "channels" / "fixtures"
APP_SECRET = "test-app-secret"
VERIFY_TOKEN = "test-verify-token"
BUTTON_SECRET = "test-button-secret-for-app-tests"
OWNER = "owner"

_ids = itertools.count(1)

__all__ = [
    "APP_SECRET",
    "BUTTON_SECRET",
    "CHANNEL_FIXTURES",
    "OWNER",
    "SEED_DIR",
    "VERIFY_TOKEN",
    "WebClient",
    "button_for",
    "inbound",
    "make_settings",
    "sign_body",
    "webhook_payload",
]


def make_settings(database_url: str, **overrides: Any) -> Settings:
    """Offline settings (fake providers, no WhatsApp client) with test-only secrets."""
    values: dict[str, Any] = {
        "thokdesk_provider_mode": "fake",
        "database_url": database_url,
        "neo4j_uri": "",
        "thokdesk_data_dir": str(SEED_DIR),
        "thokdesk_kill_switch": False,
        "whatsapp_provider": "meta",
        "whatsapp_access_token": "",
        "whatsapp_phone_number_id": "",
        "whatsapp_app_secret": APP_SECRET,
        "whatsapp_verify_token": VERIFY_TOKEN,
        "owner_wa_id": "",
        "owner_dashboard_token": "",  # explicit, so a developer's own env value never leaks in
        "demo_contacts_path": "",  # never pick up a developer's real demo phones
        "button_hmac_secret": BUTTON_SECRET,
        "offer_hmac_secret": "test-offer-secret-for-app-tests",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def inbound(
    sender: str,
    text: str | None = None,
    *,
    kind: InputKind = InputKind.TEXT,
    button: Button | None = None,
    channel: str = "webchat",
    media: MediaRef | None = None,
    message_id: str | None = None,
) -> InboundMessage:
    """An inbound message; a ``button`` makes it a tap on that button."""
    if button is not None:
        kind, text = InputKind.BUTTON, button.title
    return InboundMessage(
        message_id=message_id or f"test-{next(_ids)}",
        channel=channel,
        sender_id=sender,
        received_at=datetime.now(tz=UTC),
        kind=kind,
        text=text,
        media=media,
        button_payload=button.id if button is not None else None,
    )


def button_for(results: list[GateResult], to: str, index: int = 0) -> Button | None:
    """Button ``index`` of the last released message to ``to`` that carries buttons."""
    for result in reversed(results):
        message = result.message
        if result.released and message.to == to and len(message.buttons) > index:
            return message.buttons[index]
    return None


def sign_body(body: bytes, secret: str = APP_SECRET) -> str:
    """The ``X-Hub-Signature-256`` header value Meta would send."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def webhook_payload(sender: str, text: str, message_id: str) -> bytes:
    """A Meta-shaped text-message webhook body."""
    payload = json.loads((CHANNEL_FIXTURES / "text.json").read_text(encoding="utf-8"))
    value = payload["entry"][0]["changes"][0]["value"]
    value["contacts"][0]["wa_id"] = sender
    message = value["messages"][0]
    message.update({"from": sender, "id": message_id, "text": {"body": text}})
    return json.dumps(payload).encode("utf-8")
