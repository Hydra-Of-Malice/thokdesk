# `thokdesk.channels`: WhatsApp, the demo web chat and signed buttons

This package moves messages in and out. It does not decide anything about orders. Inbound traffic becomes `InboundMessage`; outbound traffic is an `OutboundMessage` that has already passed the outbound gate.

## Public API

```python
from thokdesk.channels import (
    sign_button,  # (order_id, version, action, secret: bytes) -> "o:{order}:{version}:{action}:{nonce}:{mac}"
    verify_button,  # (payload, secret: bytes) -> ButtonAction | None
    ButtonAction,  # order_id, version, action, nonce; .is_current(order_id, version)
    verify_signature,  # (body: bytes, "sha256=...", app_secret) -> bool (X-Hub-Signature-256)
    parse_webhook,  # (payload: dict) -> list[InboundMessage]
    delivery_failures,  # (payload: dict) -> list[DeliveryFailure] (failed "statuses")
    WhatsAppClient,  # Cloud API client over httpx (send, buttons, audio, media, mark_read)
    WhatsAppError,
    RecipientNotAllowedError,
    OutsideWindowError,
    WebChatChannel,  # in-memory channel behind the demo web chat
    ChatEntry,
    Channel,  # Protocol: send(OutboundMessage) -> message id
)
```

## Signed reply buttons (`buttons.py`)

Every reply-button id is `o:{order_id}:{version}:{action}:{nonce}:{mac}`:

| Part | Content |
|---|---|
| `order_id` | the order the tap acts on (any text without `:`, e.g. `TD-KXQRPM`) |
| `version` | the order version the message was rendered for |
| `action` | `[A-Za-z0-9_.-]{1,48}`: `confirm`, `change`, `cancel`, `accept`, `approve`, `reject`, `edit`, `offer_ok.0`, `clarify.1.2` |
| `nonce` | 6 random bytes, base64url; two cards for the same order version get different ids |
| `mac` | the first 16 bytes of HMAC-SHA256 over the other parts, base64url |

The payload is at most 256 characters, which is WhatsApp's limit for a button id. `sign_button` raises `ValueError` for an invalid action, an empty secret or order id, a negative version, or a payload that would be too long.

`verify_button` parses from the right (`rsplit(":", 4)`), so an order id with unusual characters cannot shift the fields. It compares MACs in constant time and returns `None` for anything forged, truncated or malformed. A valid MAC proves only that ThokDesk issued the button. The caller must still check that the version is current (`ButtonAction.is_current`) and that the tapper may use the action.

## WhatsApp Cloud API (`whatsapp.py`, `whatsapp_client.py`)

**Webhook.** `verify_signature` checks `X-Hub-Signature-256` with HMAC-SHA256 of the raw body and the app secret. It fails closed: a missing header, a wrong prefix or an empty secret all return `False`. `parse_webhook` reads `entry[].changes[].value.messages[]`:

| Meta `type` | `InputKind` | Notes |
|---|---|---|
| `text` | TEXT | body in `text` |
| `audio` (voice note or file) | VOICE | `media.media_id`, `mime_type` |
| `image` | IMAGE | caption becomes `text` |
| `document` | PDF if the mime type or file name says PDF; IMAGE for image mime types; otherwise TEXT with `text=None` (the app answers "unsupported") | caption becomes `text` |
| `interactive` (`button_reply`, `list_reply`) | BUTTON | `button_payload` = reply id, `text` = title |
| `button` (template quick reply) | BUTTON | `button_payload` = payload |
| `reaction`, `system`, `ephemeral`, `request_welcome` | ignored | |
| anything else (sticker, location, ...) | TEXT with `text=None` | |

`context.forwarded` and `context.frequently_forwarded` both set `forwarded=True`. The sender id is `from`, falling back to the business-scoped `from_user_id`/`user_id` when Meta omits the phone number. `statuses[]` entries are not messages; `delivery_failures` reports the failed ones with the code, title and any diagnostic details or link from Meta.
`delivery_status_counts` counts the sent, delivered and read callbacks in the batch.

**Client.** `WhatsAppClient(access_token, phone_number_id, *, graph_version="v23.0", ...)`, or `WhatsAppClient.from_settings(settings)`, which returns `None` when WhatsApp is not configured.

| Method | Behaviour |
|---|---|
| `send(message)` | text, or interactive buttons when `message.buttons` is set; then a voice note if `message.audio_path` is set |
| `send_text(to, text)` | splits text over 4,096 characters at line breaks |
| `send_buttons(to, body, buttons)` | at most 3 buttons. Titles are cut to 20 characters (19 + "…") and made unique (" 2"). A body over 1,024 characters is sent as text first, then a short "👇" message carries the buttons |
| `upload_media`, `send_audio` | upload to `/{phone_number_id}/media`, then send as a voice note |
| `download_media(media_id)` | fetches the short-lived URL and downloads at once. Media URLs expire after 5 minutes, so a 404 re-fetches the URL once |
| `mark_read(message_id, typing=False)` | blue ticks, optionally with the typing indicator |
| `health(waba_id, app_id)` | compact sending health for the WABA and phone, plus the app's subscription status |
| `subscribe(waba_id)` | subscribe the app associated with the token to WABA webhooks |

Requests are retried with exponential backoff on HTTP 429/5xx and on Meta's throttling or transient codes (4, 80007, 130429, 131000, 131016, 131056). `Retry-After` is honoured, up to 30 seconds. Other failures raise `WhatsAppError(status_code, code)`. Two cases get their own class because the fix is operational:

| Error | Code | Meaning |
|---|---|---|
| `RecipientNotAllowedError` | 131030 | the test number may only message numbers on its allowed list (add the phone in Meta's dashboard) |
| `OutsideWindowError` | 131047 | more than 24 hours since the customer's last message; only a template may be sent |

## Twilio WhatsApp Sandbox

`twilio.py` verifies form webhooks with `X-Twilio-Signature` (base64 HMAC-SHA1 of the full
callback URL and sorted form values). It maps Twilio message SIDs, profile names, and the first
supported attachment into the shared message model. The status parser maps failed and undelivered
callbacks to `DeliveryFailure`.

`TwilioClient` posts form-encoded messages with HTTP Basic auth and splits text at 1,600 characters.
It renders buttons and list choices as numbered replies, keeps the signed payloads in the database,
and accepts either a number or a case-insensitive title that identifies one pending option. Numbers
are unique per recipient and stay bound to the original signed payload. The pipeline still checks
the sender, signature, order version and status. Media downloads use Basic auth on the Twilio
endpoint. Read and typing indicators and outbound voice notes are unavailable in this transport.

## Demo web chat (`webchat.py`)

`WebChatChannel` is the fallback for demos when WhatsApp is not available. It is an in-memory, thread-safe transcript per conversation, capped at 300 entries each. `send()` takes the same `OutboundMessage` the WhatsApp client takes. `record_inbound()` logs what the user typed. `transcript(conversation, after=seq)` lets the page poll for new entries. It is labelled "Demo web chat (fallback for WhatsApp)" in the UI.

## Files

| File | Contents |
|---|---|
| `buttons.py` | `sign_button`, `verify_button`, `ButtonAction` |
| `whatsapp.py` | `verify_signature`, `parse_webhook`, `delivery_failures`; re-exports the client |
| `whatsapp_client.py` | `WhatsAppClient`, errors, text splitting, button-title fitting |
| `twilio.py`, `twilio_client.py` | Twilio form webhooks, numbered menus and media downloads |
| `webchat.py` | `WebChatChannel`, `ChatEntry` |
| `base.py` | the `Channel` protocol |

## Limitations

- Templates (needed outside the 24-hour window) are not sent. The error is raised and recorded instead.
- List messages and media-header buttons are not used; replies are text, up to 3 reply buttons, or a voice note.
- The web-chat transcript lives in memory and is lost on restart. The orders and the audit log are in the database.
