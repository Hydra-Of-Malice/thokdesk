"""pdfplumber reader, synthetic samples, audio durations, image preparation, retry helper."""

from __future__ import annotations

import io
import struct

import pytest
from PIL import Image

from thokdesk.providers import media
from thokdesk.providers.base import ProviderError
from thokdesk.providers.local import PlumberPdfReader, pdf_to_markdown, table_to_markdown
from thokdesk.providers.retry import call_with_retry
from thokdesk.providers.samples import silent_wav, text_pdf, text_png


def _ogg_page(granule: int, payload: bytes) -> bytes:
    header = b"OggS" + bytes([0, 0]) + struct.pack("<q", granule) + b"\x00" * 12
    return header + bytes([1, len(payload)]) + payload


def _opus_ogg(seconds: float, pre_skip: int = 312) -> bytes:
    head = b"OpusHead" + bytes([1, 1]) + struct.pack("<H", pre_skip) + struct.pack("<I", 48000)
    pages = [_ogg_page(0, head), _ogg_page(0, b"OpusTags"), _ogg_page(-1, b"\x00" * 10)]
    pages.insert(2, _ogg_page(int(seconds * 48000) + pre_skip, b"\x00" * 10))
    return b"".join(pages)


class TestPdf:
    def test_text_pdf_round_trips_through_pdfplumber(self) -> None:
        lines = ["PO-1042 Sharma Mart", "Maggi Masala 70g x 2 case", "Parle-G (100g) x 5 case"]
        assert pdf_to_markdown(text_pdf(lines)).splitlines() == lines

    def test_reader_reports_local_provider(self) -> None:
        doc = PlumberPdfReader().read_pdf(text_pdf(["Surf Excel 1kg x 3"]))
        assert (doc.provider, doc.model, doc.markdown) == (
            "local",
            "pdfplumber",
            "Surf Excel 1kg x 3",
        )

    def test_not_a_pdf_raises_provider_error(self) -> None:
        with pytest.raises(ProviderError):
            pdf_to_markdown(b"definitely not a pdf")

    def test_table_to_markdown(self) -> None:
        rows = [["Item", "Qty"], ["Maggi | 70g", "2"], [None, None], ["Parle-G", None]]
        assert table_to_markdown(rows) == (
            "| Item | Qty |\n| --- | --- |\n| Maggi / 70g | 2 |\n| Parle-G |  |"
        )
        assert table_to_markdown([[None]]) == ""


class TestAudio:
    def test_opus_ogg_duration_uses_last_granule_and_pre_skip(self) -> None:
        data = _opus_ogg(42.5)
        assert media.is_ogg(data)
        assert media.audio_duration_s(data) == pytest.approx(42.5)

    def test_wav_duration(self) -> None:
        assert media.audio_duration_s(silent_wav(2.5)) == pytest.approx(2.5)

    def test_unknown_formats_have_no_duration(self) -> None:
        assert media.audio_duration_s(b"ID3\x03mp3-ish") is None
        assert media.audio_duration_s(b"RIFF broken") is None
        assert media.ogg_duration_s(b"OggS but no codec header") is None

    def test_transcoding_without_ffmpeg_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(media, "ffmpeg_path", lambda: None)
        with pytest.raises(ProviderError, match="ffmpeg"):
            media.to_wav_16k_mono(b"OggS")
        with pytest.raises(ProviderError, match="ffmpeg"):
            media.to_ogg_opus(b"RIFF")


class TestImages:
    def test_prepare_image_caps_size_and_returns_png(self) -> None:
        big = Image.new("RGB", (4000, 1000), "white")
        buffer = io.BytesIO()
        big.save(buffer, format="JPEG")
        with Image.open(io.BytesIO(media.prepare_image(buffer.getvalue()))) as out:
            assert (out.format, out.size) == ("PNG", (2048, 512))

    def test_prepare_image_applies_exif_rotation(self) -> None:
        image = Image.new("RGB", (300, 100), "white")
        exif = image.getexif()
        exif[0x0112] = 6  # "rotate 90° clockwise to display"
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", exif=exif)
        with Image.open(io.BytesIO(media.prepare_image(buffer.getvalue()))) as out:
            assert out.size == (100, 300)

    def test_undecodable_image_raises(self) -> None:
        with pytest.raises(ProviderError):
            media.prepare_image(b"not an image")

    def test_text_png_is_a_png(self) -> None:
        assert text_png("Maggi 2 peti").startswith(b"\x89PNG")


class TestRetry:
    def test_retries_then_succeeds_with_backoff(self) -> None:
        outcomes = iter([TimeoutError(), TimeoutError(), "ok"])
        sleeps: list[float] = []

        def flaky() -> str:
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        result = call_with_retry(
            flaky, is_retryable=lambda e: isinstance(e, TimeoutError), sleep=sleeps.append
        )
        assert result == "ok"
        assert len(sleeps) == 2
        assert 0.5 <= sleeps[0] <= 0.625 and 1.0 <= sleeps[1] <= 1.25

    def test_server_hint_and_give_up(self) -> None:
        sleeps: list[float] = []

        def always() -> None:
            raise TimeoutError

        with pytest.raises(TimeoutError):
            call_with_retry(
                always,
                is_retryable=lambda _e: True,
                retry_after=lambda _e: 30.0,
                attempts=2,
                max_delay_s=5.0,
                sleep=sleeps.append,
            )
        assert sleeps == [5.0]

    def test_non_retryable_raises_immediately(self) -> None:
        sleeps: list[float] = []
        with pytest.raises(KeyError):
            call_with_retry(lambda: {}["x"], is_retryable=lambda e: False, sleep=sleeps.append)
        assert sleeps == []
