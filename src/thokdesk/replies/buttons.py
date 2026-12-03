"""Reply buttons and the optional signer hook.

The channels module owns button signing (``thokdesk.channels.buttons.sign_button``). Renderers
take an optional ``button_signer`` with the signature ``(order_id, version, action) -> id``;
bind the secret first, e.g. ``functools.partial(sign_button, secret=settings_secret)``.

Without a signer, ids are inert placeholders (``"unsigned:{order_id}:{version}:{action}"``):
``verify_button`` rejects them, so an unsigned message can never act on an order.

Actions use only ``[A-Za-z0-9_.-]``, as ``sign_button`` requires: ``confirm``, ``change``,
``cancel`` (read-back), ``approve``, ``reject``, ``edit`` (owner card) and
``clarify.{line_no}.{option_index}`` (clarification options).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from thokdesk.domain import Button

ButtonSigner = Callable[[str, int, str], str]
"""``(order_id, version, action) -> button id`` (at most 256 characters)."""

MAX_BUTTONS = 3  # WhatsApp reply-button limit
MAX_TITLE_CHARS = 20  # WhatsApp reply-button title limit


def make_buttons(
    choices: Sequence[tuple[str, str]],
    *,
    order_id: str | None,
    version: int | None,
    signer: ButtonSigner | None,
) -> list[Button]:
    """Buttons for up to three ``(action, title)`` choices, signed when a signer is given."""
    buttons = []
    for action, title in choices[:MAX_BUTTONS]:
        if signer is not None and order_id is not None and version is not None:
            button_id = signer(order_id, version, action)
        else:
            button_id = f"unsigned:{order_id or '-'}:{version or 0}:{action}"
        buttons.append(Button(id=button_id, title=title[:MAX_TITLE_CHARS]))
    return buttons
