"""Content and image fingerprints, and near-duplicate detection in the store."""

from __future__ import annotations

import hashlib
import random
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageEnhance

from tests.orders.factories import Clock
from thokdesk.domain import OrderLineDraft, UnitKind
from thokdesk.orders import Store, content_fingerprint, image_fingerprint
from thokdesk.orders.fingerprints import fingerprints_match, image_distance


def _draft(product: str, qty: str | None, unit: UnitKind | None = UnitKind.CASE) -> OrderLineDraft:
    return OrderLineDraft(
        raw_text=f"{qty} {product}",
        product_text=product,
        quantity=Decimal(qty) if qty is not None else None,
        unit=unit,
    )


def _chit(seed: int) -> Image.Image:
    """A synthetic 'chit': ruled lines and blocks of ink at seeded positions."""
    rng = random.Random(seed)
    image = Image.new("L", (320, 240), color=235)
    draw = ImageDraw.Draw(image)
    for y in range(30, 240, 30):
        draw.line([(10, y), (310, y)], fill=180, width=1)
    for _ in range(14):
        x, y = rng.randint(10, 250), rng.randint(10, 200)
        draw.rectangle([x, y, x + rng.randint(20, 60), y + rng.randint(6, 18)], fill=40)
    return image


def _png(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _jpeg(image: Image.Image, quality: int) -> bytes:
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


# Content fingerprints ----------------------------------------------------------------------


def test_content_fingerprint_ignores_line_order_case_spacing_and_punctuation() -> None:
    a = [_draft("Parle-G 5 wala", "2"), _draft("Surf Excel  1kg", "1", UnitKind.INNER)]
    b = [_draft("surf excel 1kg", "1.0", UnitKind.INNER), _draft("parle g, 5 wala!", "2.00")]
    assert content_fingerprint("C001", a) == content_fingerprint("C001", b)
    assert content_fingerprint("C001", a).startswith("c1:")


def test_content_fingerprint_unifies_devanagari_digits() -> None:
    assert content_fingerprint("C001", [_draft("पारले ५ वाला", "2")]) == content_fingerprint(
        "C001", [_draft("पारले 5 वाला", "2")]
    )


@pytest.mark.parametrize(
    "changed",
    [
        [_draft("parle g 5 wala", "3")],  # quantity
        [_draft("parle g 5 wala", "2", UnitKind.PIECE)],  # unit
        [_draft("parle g 10 wala", "2")],  # product
        [_draft("parle g 5 wala", "2"), _draft("parle g 5 wala", "2")],  # an extra line
    ],
)
def test_content_fingerprint_changes_with_the_order(changed: list[OrderLineDraft]) -> None:
    base = [_draft("parle g 5 wala", "2")]
    assert content_fingerprint("C001", changed) != content_fingerprint("C001", base)


def test_content_fingerprint_is_per_customer() -> None:
    lines = [_draft("parle g", "2")]
    assert content_fingerprint("C001", lines) != content_fingerprint("C002", lines)


def _ask(product: str, qty: str, asked_paise: int | None) -> OrderLineDraft:
    return _draft(product, qty).model_copy(update={"asked_unit_price_paise": asked_paise})


def test_a_price_ask_on_the_same_items_is_not_the_same_order() -> None:
    order = content_fingerprint("C001", [_draft("maggi", "100")])
    ask = content_fingerprint("C001", [_ask("maggi", "100", 11600)])
    counter = content_fingerprint("C001", [_ask("maggi", "100", 12000)])
    assert len({order, ask, counter}) == 3
    assert ask == content_fingerprint("C001", [_ask("maggi", "100", 11600)])  # a true re-send


def test_lines_without_an_asked_price_keep_their_key() -> None:
    plain = [_draft("parle g 5 wala", "2"), _ask("surf", "1", None), _ask("lux", "3", 0)]
    expected = "\x1e".join(
        [
            "C001",
            *sorted(
                [
                    "parle g 5 wala\x1f2\x1fcase\x1f",
                    "surf\x1f1\x1fcase\x1f",
                    "lux\x1f3\x1fcase\x1f",
                ]
            ),
        ]
    )
    digest = hashlib.sha256(expected.encode("utf-8")).hexdigest()
    assert content_fingerprint("C001", plain) == "c1:" + digest


def test_a_price_ask_after_an_order_is_not_flagged_but_a_resent_ask_is(
    store: Store, clock: Clock
) -> None:
    order = content_fingerprint("C001", [_draft("maggi", "100")])
    ask = content_fingerprint("C001", [_ask("maggi", "100", 11600)])
    assert store.record_fingerprint("C001", order, "O-1") is None
    clock.advance(minutes=5)
    assert store.record_fingerprint("C001", ask, "O-2") is None  # negotiation, not a re-send
    clock.advance(minutes=5)
    assert store.record_fingerprint("C001", ask, "O-3") == "O-2"


def test_missing_quantity_falls_back_to_the_quantity_text() -> None:
    a = _draft("parle", None).model_copy(update={"quantity_text": "Do Peti"})
    b = _draft("parle", None).model_copy(update={"quantity_text": "do peti"})
    c = _draft("parle", None).model_copy(update={"quantity_text": "das peti"})
    assert content_fingerprint("C001", [a]) == content_fingerprint("C001", [b])
    assert content_fingerprint("C001", [a]) != content_fingerprint("C001", [c])


# Image fingerprints ------------------------------------------------------------------------


def test_slightly_altered_chit_is_a_near_duplicate() -> None:
    original = _chit(seed=7)
    altered = ImageEnhance.Brightness(original).enhance(1.08)
    ImageDraw.Draw(altered).ellipse([300, 220, 306, 226], fill=0)  # a small smudge
    a = image_fingerprint(_png(original))
    b = image_fingerprint(_jpeg(altered, quality=70))  # re-sent as a compressed JPEG
    assert a.startswith("p1:") and len(a) == 3 + 16
    assert image_distance(a, b) <= 6
    assert fingerprints_match(a, b, max_image_distance=6)


def test_a_different_chit_is_not_a_near_duplicate() -> None:
    a = image_fingerprint(_png(_chit(seed=7)))
    b = image_fingerprint(_png(_chit(seed=99)))
    assert image_distance(a, b) > 6
    assert not fingerprints_match(a, b, max_image_distance=6)


def test_image_fingerprint_rejects_non_images() -> None:
    with pytest.raises(ValueError, match="not a readable image"):
        image_fingerprint(b"%PDF-1.7 not an image")


def test_content_and_image_fingerprints_never_match_each_other() -> None:
    image = image_fingerprint(_png(_chit(seed=1)))
    content = content_fingerprint("C001", [_draft("parle", "2")])
    assert not fingerprints_match(image, content, max_image_distance=64)


# Store: near-duplicate window --------------------------------------------------------------


def test_same_content_within_the_window_points_at_the_earlier_order(
    store: Store, clock: Clock
) -> None:
    fp = content_fingerprint("C001", [_draft("parle g", "2")])
    assert store.record_fingerprint("C001", fp, "O-1") is None
    clock.advance(minutes=29)
    assert store.record_fingerprint("C001", fp, "O-2") == "O-1"
    clock.advance(minutes=5)
    assert store.record_fingerprint("C001", fp, "O-3") == "O-2"  # the most recent match


def test_same_content_after_the_window_is_not_a_duplicate(store: Store, clock: Clock) -> None:
    fp = content_fingerprint("C001", [_draft("parle g", "2")])
    store.record_fingerprint("C001", fp, "O-1")
    clock.advance(minutes=31)
    assert store.record_fingerprint("C001", fp, "O-2") is None


def test_other_customers_and_other_content_are_not_duplicates(store: Store) -> None:
    fp = content_fingerprint("C001", [_draft("parle g", "2")])
    other = content_fingerprint("C001", [_draft("surf", "1")])
    store.record_fingerprint("C001", fp, "O-1")
    assert store.record_fingerprint("C002", fp, "O-2") is None
    assert store.record_fingerprint("C001", other, "O-3") is None


def test_recording_the_same_order_twice_is_harmless(store: Store) -> None:
    fp = content_fingerprint("C001", [_draft("parle g", "2")])
    assert store.record_fingerprint("C001", fp, "O-1") is None
    assert store.record_fingerprint("C001", fp, "O-1") is None  # retried handler


def test_resent_chit_photo_is_caught_by_perceptual_hash(store: Store, clock: Clock) -> None:
    original = image_fingerprint(_png(_chit(seed=7)))
    resent = image_fingerprint(_jpeg(_chit(seed=7), quality=60))
    store.record_fingerprint("C001", original, "O-1")
    clock.advance(minutes=10)
    assert store.record_fingerprint("C001", resent, "O-2") == "O-1"


def test_duplicate_window_is_configurable(clock: Clock) -> None:
    wide = Store("sqlite://", clock=clock, duplicate_window=timedelta(hours=48))
    wide.create_all()
    fp = content_fingerprint("C001", [_draft("parle g", "2")])
    wide.record_fingerprint("C001", fp, "O-1")
    clock.advance(hours=47)
    assert wide.record_fingerprint("C001", fp, "O-2") == "O-1"
    wide.close()
