"""Intake: turn any inbound message (text, voice note, photo, PDF) into text.

See :func:`to_text` and ``README.md`` in this package.
"""

from thokdesk.intake.convert import (
    ALT_CAPTION,
    ALT_CROSSCHECK,
    ALT_PDF_READER,
    ALT_PDF_TEXT_LAYER,
    ALT_PRIMARY,
    is_unreadable,
    to_text,
)
from thokdesk.intake.language import language_of

__all__ = [
    "ALT_CAPTION",
    "ALT_CROSSCHECK",
    "ALT_PDF_READER",
    "ALT_PDF_TEXT_LAYER",
    "ALT_PRIMARY",
    "is_unreadable",
    "language_of",
    "to_text",
]
