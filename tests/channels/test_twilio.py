"""Offline coverage of Twilio's signed form webhook and WhatsApp message fields."""

import pytest

from thokdesk.channels import twilio
from thokdesk.domain.enums import InputKind

SIGNED_URL = "https://desk.example/webhook/twilio?foo=1&bar=2"
SIGNED_PARAMS = [
    ("To", "+18005551212"),
    ("From", "+14158675309"),
    ("Digits", "1234"),
    ("Caller", "+14158675309"),
    ("CallSid", "CA1234567890ABCDE"),
]
SIGNATURE = "8G9Tx0QMcAXhyvZLZsaW1sR3R4Q="
TEXT_FORM = {
    "From": "whatsapp:+919999900001",
    "MessageSid": "SMtest",
    "ProfileName": "Kirana Shop",
    "Body": "2 peti chai",
    "NumMedia": "0",
}


def test_signature_with_query_string_and_unsorted_form_fields() -> None:
    assert twilio.verify_signature(SIGNED_URL, SIGNED_PARAMS, SIGNATURE, "12345")
    assert not twilio.verify_signature(SIGNED_URL, SIGNED_PARAMS, "", "12345")
    assert not twilio.verify_signature(SIGNED_URL, SIGNED_PARAMS, SIGNATURE, "")
    assert not twilio.verify_signature(SIGNED_URL, SIGNED_PARAMS, "incorrect", "12345")
    assert not twilio.verify_signature(
        SIGNED_URL.partition("?")[0], SIGNED_PARAMS, SIGNATURE, "12345"
    )
    changed = [*SIGNED_PARAMS, ("Digits", "8")]
    assert not twilio.verify_signature(SIGNED_URL, changed, SIGNATURE, "12345")


def test_parse_text_and_native_button_fields() -> None:
    message = twilio.parse_webhook(TEXT_FORM)
    assert message is not None
    assert (message.sender_id, message.sender_name) == ("919999900001", "Kirana Shop")
    assert (message.message_id, message.channel, message.kind, message.text) == (
        "SMtest",
        "whatsapp",
        InputKind.TEXT,
        "2 peti chai",
    )
    button = twilio.parse_webhook({**TEXT_FORM, "ButtonPayload": "signed-id", "ButtonText": "Yes"})
    assert button is not None
    assert (button.kind, button.button_payload, button.text) == (
        InputKind.BUTTON,
        "signed-id",
        "Yes",
    )
    title = twilio.parse_webhook({**TEXT_FORM, "ButtonText": "Yes"})
    assert title is not None
    assert (title.kind, title.text) == (InputKind.TEXT, "Yes")
    assert twilio.parse_webhook({**TEXT_FORM, "From": "+919999900001"}) is None


@pytest.mark.parametrize(
    ("mime", "kind"),
    [
        ("audio/ogg", InputKind.VOICE),
        ("image/jpeg", InputKind.IMAGE),
        ("application/pdf", InputKind.PDF),
    ],
)
def test_parse_inbound_media(mime: str, kind: InputKind) -> None:
    url = "https://api.twilio.com/2010-04-01/Accounts/ACtest/Messages/SMtest/Media/MEtest"
    message = twilio.parse_webhook(
        {**TEXT_FORM, "NumMedia": "1", "MediaUrl0": url, "MediaContentType0": mime}
    )
    assert message is not None and message.media is not None
    assert (message.kind, message.media.media_id, message.media.mime_type) == (kind, url, mime)
