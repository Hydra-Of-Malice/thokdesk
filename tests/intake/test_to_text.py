"""intake.to_text with fakes, for all four input kinds, including every failure path."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import ClassVar

import pytest

from thokdesk.domain.enums import InputKind, Language, ReasonCode
from thokdesk.domain.messages import InboundMessage, MediaRef
from thokdesk.intake import (
    ALT_CAPTION,
    ALT_CROSSCHECK,
    ALT_PDF_READER,
    ALT_PDF_TEXT_LAYER,
    ALT_PRIMARY,
    is_unreadable,
    to_text,
)
from thokdesk.providers.fakes import (
    FailingProvider,
    FakeImageReader,
    FakePdfReader,
    FakeSpeechToText,
    fake_provider_set,
)
from thokdesk.providers.local import PlumberPdfReader
from thokdesk.providers.samples import text_pdf

VOICE = b"OggS voice-note-1"
PHOTO = b"\xff\xd8\xff photo-of-chit"


def message(kind: InputKind, text: str | None = None, mime: str | None = None) -> InboundMessage:
    return InboundMessage(
        message_id="wamid.1",
        sender_id="919800000001",
        received_at=datetime(2026, 12, 3, 10, 30, tzinfo=UTC),
        kind=kind,
        text=text,
        media=MediaRef(mime_type=mime) if mime else None,
    )


class Boom:
    """A provider that breaks the contract by raising a non-ProviderError."""

    name = "boom"

    def transcribe(self, *_args: object, **_kwargs: object) -> None:
        raise KeyError("unexpected")

    def read_image(self, *_args: object) -> None:
        raise RuntimeError("unexpected")


class TestText:
    @pytest.mark.parametrize(
        ("text", "language"),
        [
            ("Bhaiya 2 peti Maggi bhej do", Language.HINGLISH),
            ("मुझे दो पेटी मैगी चाहिए", Language.HINDI),
            ("Please send 2 cases of Maggi", Language.ENGLISH),
        ],
    )
    def test_passthrough_with_language(self, text: str, language: Language) -> None:
        summary = to_text(message(InputKind.TEXT, text), None, fake_provider_set())
        assert (summary.kind, summary.text, summary.language) == (InputKind.TEXT, text, language)
        assert summary.reason_codes == []
        assert summary.provider_notes == ["text: passthrough"]

    def test_button_title_passes_through(self) -> None:
        summary = to_text(message(InputKind.BUTTON, "Haan, confirm"), None, fake_provider_set())
        assert (summary.kind, summary.text) == (InputKind.BUTTON, "Haan, confirm")

    def test_empty_text(self) -> None:
        summary = to_text(message(InputKind.TEXT), None, fake_provider_set())
        assert (summary.text, summary.language) == ("", Language.HINGLISH)


class TestVoice:
    def test_both_readings_kept_primary_wins(self) -> None:
        primary = FakeSpeechToText({VOICE: "मुझे Maggi दो पेटी चाहिए"}, name="saaras")
        cross = FakeSpeechToText({VOICE: "मुझे मैगी बारह पेटी चाहिए"}, name="whisper")
        providers = fake_provider_set(stt_primary=primary, stt_crosscheck=cross)
        summary = to_text(
            message(InputKind.VOICE, mime="audio/ogg; codecs=opus"),
            VOICE,
            providers,
            keyterms=["Maggi", "Parle-G"],
        )
        assert summary.text == "मुझे Maggi दो पेटी चाहिए"
        assert summary.language is Language.HINDI
        assert summary.alt_texts == {
            ALT_PRIMARY: "मुझे Maggi दो पेटी चाहिए",
            ALT_CROSSCHECK: "मुझे मैगी बारह पेटी चाहिए",
        }
        assert summary.reason_codes == []  # disagreement is judged after extraction
        assert primary.calls[0]["keyterms"] == ["Maggi", "Parle-G"]
        assert cross.calls[0]["keyterms"] == ["Maggi", "Parle-G"]
        assert primary.calls[0]["mime_type"] == "audio/ogg; codecs=opus"
        assert any("saaras ok" in note for note in summary.provider_notes)

    def test_primary_failure_uses_crosscheck(self) -> None:
        providers = fake_provider_set(
            stt_primary=FailingProvider("quota"),
            stt_crosscheck=FakeSpeechToText({VOICE: "do peti maggi"}),
        )
        summary = to_text(message(InputKind.VOICE, mime="audio/ogg"), VOICE, providers)
        assert summary.text == "do peti maggi"
        assert summary.alt_texts == {ALT_CROSSCHECK: "do peti maggi"}
        assert any("quota" in note for note in summary.provider_notes)
        assert any("cross-check reading only" in note for note in summary.provider_notes)

    def test_missing_crosscheck_is_noted(self) -> None:
        providers = fake_provider_set(
            stt_primary=FakeSpeechToText({VOICE: "do peti"}), stt_crosscheck=None
        )
        summary = to_text(message(InputKind.VOICE), VOICE, providers)
        assert summary.alt_texts == {ALT_PRIMARY: "do peti"}
        assert "stt_crosscheck: not configured" in summary.provider_notes
        assert any("single reading" in note for note in summary.provider_notes)

    def test_all_stt_failures_never_raise(self) -> None:
        providers = fake_provider_set(stt_primary=Boom(), stt_crosscheck=FailingProvider())
        summary = to_text(message(InputKind.VOICE), VOICE, providers)
        assert (summary.text, summary.alt_texts) == ("", {})
        assert any("KeyError" in note for note in summary.provider_notes)
        assert any("no transcript" in note for note in summary.provider_notes)

    def test_no_audio_bytes(self) -> None:
        summary = to_text(message(InputKind.VOICE, mime="audio/ogg"), None, fake_provider_set())
        assert summary.text == ""
        assert "no media bytes" in summary.provider_notes[0]


class TestImage:
    def test_ocr_text_and_caption(self) -> None:
        reader = FakeImageReader({PHOTO: "| Maal | Qty |\n| Maggi | 2 peti |\n| Parle-G | 5 |"})
        summary = to_text(
            message(InputKind.IMAGE, "ye wala bhej do", "image/jpeg"),
            PHOTO,
            fake_provider_set(image_reader=reader),
        )
        assert "Maggi" in summary.text
        assert summary.reason_codes == []
        assert summary.alt_texts == {ALT_CAPTION: "ye wala bhej do"}
        assert summary.language is Language.HINGLISH  # from the caption, not the printed chit
        assert reader.calls[0]["mime_type"] == "image/jpeg"

    @pytest.mark.parametrize("reader", [FailingProvider("SIE down"), Boom(), None])
    def test_reader_failure_flags_low_confidence(self, reader: object) -> None:
        summary = to_text(
            message(InputKind.IMAGE, mime="image/jpeg"),
            PHOTO,
            fake_provider_set(image_reader=reader),
        )
        assert summary.reason_codes == [ReasonCode.OCR_LOW_CONFIDENCE]
        assert summary.text == ""

    @pytest.mark.parametrize("garbage", ["", "| | |\n|---|---|", "~~ ** .. ;; ?? !! @@ ##"])
    def test_unreadable_ocr_flags_low_confidence(self, garbage: str) -> None:
        reader = FakeImageReader({PHOTO: garbage})
        summary = to_text(message(InputKind.IMAGE), PHOTO, fake_provider_set(image_reader=reader))
        assert summary.reason_codes == [ReasonCode.OCR_LOW_CONFIDENCE]

    def test_no_image_bytes(self) -> None:
        summary = to_text(message(InputKind.IMAGE, "photo"), None, fake_provider_set())
        assert summary.reason_codes == [ReasonCode.OCR_LOW_CONFIDENCE]
        assert summary.alt_texts == {ALT_CAPTION: "photo"}


class TestPdf:
    LINES: ClassVar[list[str]] = [
        "PO-2211 Sharma Mini Mart",
        "Maggi Masala 70g x 2 case",
        "Parle-G 100g x 5 case",
    ]
    PDF = text_pdf(LINES)

    def test_reader_table_kept_and_both_readings_recorded(self) -> None:
        table = "| SKU | Qty |\n|---|---|\n| Maggi Masala 70g | 2 |\n| Parle-G 100g | 5 |"
        reader = FakePdfReader({self.PDF: table})
        summary = to_text(
            message(InputKind.PDF, mime="application/pdf"),
            self.PDF,
            fake_provider_set(pdf_reader=reader),
        )
        assert summary.text == table
        assert summary.language is Language.ENGLISH
        assert summary.alt_texts[ALT_PDF_READER] == table
        assert "Parle-G 100g x 5 case" in summary.alt_texts[ALT_PDF_TEXT_LAYER]
        assert [n.split(":")[0] for n in summary.provider_notes] == ["pdf_reader", "pdf_text_layer"]

    def test_text_layer_wins_when_reader_merges_lines(self) -> None:
        merged = " ".join(self.LINES)  # what docling returned live for a 3-line PO
        reader = FakePdfReader({self.PDF: merged})
        summary = to_text(message(InputKind.PDF), self.PDF, fake_provider_set(pdf_reader=reader))
        assert summary.text.splitlines() == self.LINES
        assert summary.alt_texts[ALT_PDF_READER] == merged
        assert any("text layer keeps more lines" in n for n in summary.provider_notes)

    @pytest.mark.parametrize("reader", [FailingProvider("docling down"), None])
    def test_text_layer_used_without_reader(self, reader: object) -> None:
        summary = to_text(message(InputKind.PDF), self.PDF, fake_provider_set(pdf_reader=reader))
        assert "Maggi Masala 70g x 2 case" in summary.text
        assert summary.reason_codes == []
        assert ALT_PDF_READER not in summary.alt_texts
        assert any("pdf_text_layer: local:pdfplumber ok" in n for n in summary.provider_notes)

    def test_empty_reader_output_uses_text_layer(self) -> None:
        reader = FakePdfReader({self.PDF: "   "})
        summary = to_text(message(InputKind.PDF), self.PDF, fake_provider_set(pdf_reader=reader))
        assert "PO-2211" in summary.text
        assert ALT_PDF_READER not in summary.alt_texts

    def test_plumber_reader_is_not_run_twice(self) -> None:
        summary = to_text(
            message(InputKind.PDF), self.PDF, fake_provider_set(pdf_reader=PlumberPdfReader())
        )
        assert len(summary.provider_notes) == 1
        assert set(summary.alt_texts) == {ALT_PDF_READER}

    def test_scanned_pdf_reader_wins_over_empty_text_layer(self) -> None:
        scan = b"%PDF-1.4 scanned image only, no text layer"
        reader = FakePdfReader({scan: "Maggi 2 peti\nParle-G 5 dabba"})
        summary = to_text(message(InputKind.PDF), scan, fake_provider_set(pdf_reader=reader))
        assert summary.text == "Maggi 2 peti\nParle-G 5 dabba"
        assert summary.reason_codes == []
        assert any("pdf_text_layer" in n and "failed" in n for n in summary.provider_notes)

    def test_scanned_pdf_without_reader_flags_low_confidence(self) -> None:
        summary = to_text(
            message(InputKind.PDF),
            b"%PDF-1.4 scanned image only, no text layer",
            fake_provider_set(pdf_reader=FailingProvider()),
        )
        assert summary.reason_codes == [ReasonCode.OCR_LOW_CONFIDENCE]
        assert summary.alt_texts == {}


@pytest.mark.parametrize(
    ("text", "unreadable"),
    [
        ("Maggi 2 peti", False),
        ("मैगी दो पेटी", False),
        ("| Maggi | 2 |", False),
        ("ab", True),
        ("", True),
        ("?? ~~ !! .. a1", True),
    ],
)
def test_is_unreadable(text: str, unreadable: bool) -> None:
    assert is_unreadable(text) is unreadable
