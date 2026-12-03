"""``to_text``: turn any inbound message (text, voice note, photo, PDF) into text.

This step never raises because a provider failed. It always returns an ``InputKindSummary``
whose ``provider_notes`` say what ran, what failed and why, and whose ``reason_codes`` tell the
pipeline when to ask the buyer instead of guessing (``OCR_LOW_CONFIDENCE``).
"""

from __future__ import annotations

import logging
import unicodedata
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from thokdesk.domain.enums import InputKind, Language, ReasonCode
from thokdesk.domain.messages import InboundMessage, InputKindSummary
from thokdesk.intake.language import language_of
from thokdesk.providers.base import DocumentText, ProviderSet, Transcript
from thokdesk.providers.local import PlumberPdfReader

logger = logging.getLogger(__name__)

ALT_PRIMARY = "stt_primary"
"""``alt_texts`` key of the primary transcript (Sarvam Saaras in the default arm)."""
ALT_CROSSCHECK = "stt_crosscheck"
"""``alt_texts`` key of the cross-check transcript (SIE Whisper in the default arm)."""
ALT_CAPTION = "caption"
"""``alt_texts`` key of a photo/PDF caption typed by the sender."""
ALT_PDF_READER = "pdf_reader"
"""``alt_texts`` key of the PDF reader's Markdown (SIE docling in the default arm)."""
ALT_PDF_TEXT_LAYER = "pdf_text_layer"
"""``alt_texts`` key of the PDF's own text layer, read locally with pdfplumber."""

MIN_READABLE_CHARS = 3
MIN_READABLE_SHARE = 0.5
_DEFAULT_MIME = {InputKind.VOICE: "audio/ogg", InputKind.IMAGE: "image/jpeg"}
_TABLE_CHROME = set("|-:#*`>_=+")


def to_text(
    message: InboundMessage,
    media_bytes: bytes | None,
    providers: ProviderSet,
    *,
    keyterms: list[str] | None = None,
) -> InputKindSummary:
    """Text for extraction, the reply language, notes, alternative readings and reason codes.

    * TEXT / BUTTON: the body passes through.
    * VOICE: primary and cross-check STT run in parallel; both readings go into ``alt_texts``
      (``ALT_PRIMARY``, ``ALT_CROSSCHECK``); the text is the primary one when available.
      Comparing them happens after extraction (``extraction.compare_readings``).
    * IMAGE: ``image_reader``; ``OCR_LOW_CONFIDENCE`` if it fails or reads near-nothing.
    * PDF: ``pdf_reader`` and the local ``pdfplumber`` text layer; both readings go into
      ``alt_texts``. The text is the reader's unless it failed, is unreadable, or kept fewer
      lines than the text layer (docling can merge order lines into one paragraph).
      ``OCR_LOW_CONFIDENCE`` if neither is readable (e.g. a scanned PDF and docling down).
    """
    caption = (message.text or "").strip()
    if message.kind in (InputKind.TEXT, InputKind.BUTTON):
        return InputKindSummary(
            kind=message.kind,
            text=caption,
            language=language_of(caption),
            provider_notes=[f"{message.kind}: passthrough"],
        )
    if not media_bytes:
        return _no_media(message, caption)
    mime = message.media.mime_type if message.media else _DEFAULT_MIME.get(message.kind, "")
    if message.kind is InputKind.VOICE:
        return _voice(media_bytes, mime, providers, keyterms, caption)
    if message.kind is InputKind.IMAGE:
        return _image(media_bytes, mime, providers, caption)
    return _pdf(media_bytes, providers, caption)


def _attempt[T](step: str, provider: Any, call: Callable[[Any], T]) -> tuple[T | None, str]:
    """Run one provider call; return (result or None, a one-line note). Never raises."""
    if provider is None:
        return None, f"{step}: not configured"
    try:
        result = call(provider)
    except Exception as exc:
        logger.warning("intake %s (%s) failed: %s", step, provider.name, exc)
        return None, f"{step}: {provider.name} failed ({type(exc).__name__}: {str(exc)[:160]})"
    latency = getattr(result, "latency_ms", 0.0)
    return result, f"{step}: {provider.name} ok ({latency:.0f} ms)"


def _no_media(message: InboundMessage, caption: str) -> InputKindSummary:
    reasons = [] if message.kind is InputKind.VOICE else [ReasonCode.OCR_LOW_CONFIDENCE]
    return InputKindSummary(
        kind=message.kind,
        text=caption,
        language=language_of(caption),
        provider_notes=[f"{message.kind}: no media bytes; using the caption only"],
        alt_texts={ALT_CAPTION: caption} if caption else {},
        reason_codes=reasons,
    )


def _voice(
    audio: bytes,
    mime: str,
    providers: ProviderSet,
    keyterms: list[str] | None,
    caption: str,
) -> InputKindSummary:
    def transcribe(provider: Any) -> Transcript:
        return provider.transcribe(audio, mime, keyterms=keyterms)

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="intake-stt") as pool:
        primary_job = pool.submit(_attempt, ALT_PRIMARY, providers.stt_primary, transcribe)
        cross_job = pool.submit(_attempt, ALT_CROSSCHECK, providers.stt_crosscheck, transcribe)
        (primary, primary_note), (cross, cross_note) = primary_job.result(), cross_job.result()

    notes = [primary_note, cross_note]
    alt_texts = {key: t.text for key, t in ((ALT_PRIMARY, primary), (ALT_CROSSCHECK, cross)) if t}
    chosen = primary or cross
    if chosen is None:
        notes.append("voice: no transcript; ask the sender to type the order")
        text = caption
    else:
        text = chosen.text
        if primary is None:
            notes.append("voice: primary STT unavailable; using the cross-check reading only")
        elif cross is None:
            notes.append("voice: single reading; no cross-check comparison possible")
    hint = chosen.language if chosen and chosen.language else Language.HINGLISH
    return InputKindSummary(
        kind=InputKind.VOICE,
        text=text,
        language=language_of(text, default=hint),
        provider_notes=notes,
        alt_texts=alt_texts,
    )


def is_unreadable(text: str) -> bool:
    """True when OCR output is too short or mostly noise to trust.

    Counts letters, digits and combining marks (Devanagari matras) against all other visible
    characters, ignoring whitespace and Markdown table chrome.
    """
    visible = [ch for ch in text if not ch.isspace() and ch not in _TABLE_CHROME]
    good = sum(unicodedata.category(ch)[0] in "LNM" for ch in visible)
    return good < MIN_READABLE_CHARS or good / len(visible) < MIN_READABLE_SHARE


def _document_summary(
    kind: InputKind,
    doc: DocumentText | None,
    notes: list[str],
    caption: str,
    readings: dict[str, str] | None = None,
) -> InputKindSummary:
    text = doc.markdown.strip() if doc else ""
    reasons = [ReasonCode.OCR_LOW_CONFIDENCE] if is_unreadable(text) else []
    if reasons:
        notes.append(f"{kind}: unreadable or empty; ask the sender to confirm or type the order")
    if caption:
        notes.append(f"{kind}: caption kept in alt_texts")
    reply_basis = caption or text
    return InputKindSummary(
        kind=kind,
        text=text,
        language=language_of(reply_basis),
        provider_notes=notes,
        alt_texts={**(readings or {}), **({ALT_CAPTION: caption} if caption else {})},
        reason_codes=reasons,
    )


def _image(image: bytes, mime: str, providers: ProviderSet, caption: str) -> InputKindSummary:
    doc, note = _attempt(
        "image_reader", providers.image_reader, lambda p: p.read_image(image, mime)
    )
    return _document_summary(InputKind.IMAGE, doc, [note], caption)


def _readable(doc: DocumentText | None) -> bool:
    return doc is not None and not is_unreadable(doc.markdown)


def _line_count(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip())


def _pdf(pdf: bytes, providers: ProviderSet, caption: str) -> InputKindSummary:
    reader, note = _attempt("pdf_reader", providers.pdf_reader, lambda p: p.read_pdf(pdf))
    notes = [note]
    layer = None
    if not isinstance(providers.pdf_reader, PlumberPdfReader):
        layer, layer_note = _attempt(
            "pdf_text_layer", PlumberPdfReader(), lambda p: p.read_pdf(pdf)
        )
        notes.append(layer_note)
    chosen = reader if _readable(reader) else None
    if _readable(layer) and (
        chosen is None or _line_count(layer.markdown) > _line_count(chosen.markdown)
    ):
        if chosen is not None:
            notes.append("pdf: the text layer keeps more lines than pdf_reader; using it")
        chosen = layer
    readings = {ALT_PDF_READER: reader, ALT_PDF_TEXT_LAYER: layer}
    kept = {key: doc.markdown.strip() for key, doc in readings.items() if _readable(doc)}
    return _document_summary(InputKind.PDF, chosen, notes, caption, kept)
