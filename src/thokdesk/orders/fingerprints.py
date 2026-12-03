"""Fingerprints for spotting re-sent orders that WhatsApp message ids cannot catch.

* :func:`content_fingerprint`: the same items in any order, with any spacing, case, digits
  script or punctuation, give the same fingerprint (``"c1:"`` + SHA-256 hex). An asked price is
  part of a line, so a price ask on the items of an earlier order is not a re-sent order.
* :func:`image_fingerprint`: a perceptual hash of a chit photo (``"p1:"`` + 64-bit pHash hex),
  so a re-sent or re-compressed photo lands within a few bits of the original.

The prefixes let one table hold both kinds; :func:`fingerprints_match` compares them.
"""

from __future__ import annotations

import hashlib
import unicodedata
from decimal import Decimal
from io import BytesIO

import imagehash
from PIL import Image, ImageOps, UnidentifiedImageError

from thokdesk.domain import OrderLineDraft
from thokdesk.parsing import normalize

CONTENT_PREFIX = "c1:"
IMAGE_PREFIX = "p1:"
_FIELD_SEP = "\x1f"
_LINE_SEP = "\x1e"
_ASK_MARK = "ask="


def content_fingerprint(customer_id: str, lines: list[OrderLineDraft]) -> str:
    """Order-insensitive hash of the customer and each line's normalised product and quantity.

    A line's asked unit price is part of its content, so "maggi 100 peti" and the negotiation
    "maggi 100 peti 116 lagao" never look like the same order, while a re-sent identical price
    ask still does.
    """
    keys = sorted(_line_key(line) for line in lines)
    body = _LINE_SEP.join([customer_id, *keys])
    return CONTENT_PREFIX + hashlib.sha256(body.encode("utf-8")).hexdigest()


def image_fingerprint(image_bytes: bytes) -> str:
    """Perceptual hash (pHash) of an image, after applying its EXIF orientation.

    Raises:
        ValueError: ``image_bytes`` is not an image Pillow can read.
    """
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            upright = ImageOps.exif_transpose(image)
            return IMAGE_PREFIX + str(imagehash.phash(upright))
    except (UnidentifiedImageError, OSError) as err:
        raise ValueError("not a readable image") from err


def image_distance(a: str, b: str) -> int:
    """Hamming distance in bits between two image fingerprints."""
    left = imagehash.hex_to_hash(_strip(a, IMAGE_PREFIX))
    right = imagehash.hex_to_hash(_strip(b, IMAGE_PREFIX))
    return int(left - right)


def fingerprints_match(a: str, b: str, *, max_image_distance: int) -> bool:
    """Image fingerprints match within ``max_image_distance`` bits; anything else must be equal."""
    if a.startswith(IMAGE_PREFIX) and b.startswith(IMAGE_PREFIX):
        return image_distance(a, b) <= max_image_distance
    return a == b


def _line_key(line: OrderLineDraft) -> str:
    if line.quantity is not None:
        qty = _format_decimal(line.quantity)
    else:
        qty = _clean(line.quantity_text or "")
    unit = line.unit.value if line.unit is not None else ""
    price_point = str(line.price_point_paise or "")
    fields = [_clean(line.product_text), qty, unit, price_point]
    if line.asked_unit_price_paise:
        # A price ask is different content from the plain order of the same items. Lines
        # without an asked price keep their earlier key.
        fields.append(f"{_ASK_MARK}{line.asked_unit_price_paise}")
    return _FIELD_SEP.join(fields)


def _clean(text: str) -> str:
    """``parsing.normalize`` plus punctuation removed, so "Parle-G," and "parle g" agree."""
    normalized = normalize(text)
    no_punct = "".join(" " if unicodedata.category(ch).startswith("P") else ch for ch in normalized)
    return " ".join(no_punct.split())


def _format_decimal(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _strip(fingerprint: str, prefix: str) -> str:
    if not fingerprint.startswith(prefix):
        raise ValueError(f"not an image fingerprint: {fingerprint!r}")
    return fingerprint[len(prefix) :]
