"""Real SIE / Sarvam calls. Skipped unless the keys are configured (``.env`` or environment).

Run with ``pytest -m live tests/providers/test_live.py``. Each test makes one tiny call; the
large generation models are called at most once per run to save credits.
"""

from __future__ import annotations

import pytest

from thokdesk.config import Settings
from thokdesk.domain.enums import Language
from thokdesk.providers.base import ProviderSet
from thokdesk.providers.factory import build_providers
from thokdesk.providers.samples import silent_wav, text_pdf, text_png

pytestmark = pytest.mark.live

_SETTINGS = Settings()
needs_sie = pytest.mark.skipif(not _SETTINGS.sie_api_key, reason="SIE_API_KEY not set")
needs_sarvam = pytest.mark.skipif(not _SETTINGS.sarvam_api_key, reason="SARVAM_API_KEY not set")


@pytest.fixture(scope="module")
def live() -> ProviderSet:
    return build_providers(_SETTINGS.model_copy(update={"thokdesk_provider_mode": "live"}))


@needs_sie
def test_sie_embedder(live: ProviderSet) -> None:
    vectors = live.embedder.embed(["Maggi Masala 70g", "मैगी मसाला"], kind="document")
    assert len(vectors) == 2 and len(vectors[0]) == 1024


@needs_sie
def test_sie_reranker(live: ProviderSet) -> None:
    scores = live.reranker.rerank("do peti maggi", ["Parle-G Biscuit 100g", "Maggi Masala 70g"])
    assert scores[1] > scores[0]


@needs_sie
def test_sie_guard(live: ProviderSet) -> None:
    verdict = live.guard.check("Ji, 2 peti Maggi ₹1,160. Confirm karein?")
    assert verdict.label != "unparsed"
    assert verdict.allowed


@needs_sie
def test_sie_structured_llm(live: ProviderSet) -> None:
    schema = {
        "type": "object",
        "properties": {"product_text": {"type": "string"}, "quantity_text": {"type": "string"}},
        "required": ["product_text", "quantity_text"],
    }
    result = live.extractor_llm.generate_json(
        system="Copy the product and quantity phrases from the order line, verbatim.",
        prompt="2 peti Maggi bhej do",
        schema=schema,
        max_tokens=64,
    )
    assert "maggi" in result["product_text"].lower()


@needs_sie
def test_sie_pdf_reader(live: ProviderSet) -> None:
    # docling may merge these lines into one paragraph; intake keeps the text layer for that.
    lines = ["PURCHASE ORDER PO-7", "Maggi Masala 70g x 2 case", "Parle-G 100g x 5 case"]
    markdown = live.pdf_reader.read_pdf(text_pdf(lines)).markdown
    assert "Maggi" in markdown


@needs_sie
def test_sie_image_reader(live: ProviderSet) -> None:
    doc = live.image_reader.read_image(text_png("Maggi 2 peti"), "image/png")
    assert "maggi" in doc.markdown.lower()


@needs_sie
def test_sie_whisper(live: ProviderSet) -> None:
    whisper = live.stt_crosscheck or live.stt_primary
    transcript = whisper.transcribe(silent_wav(1.0), "audio/wav")
    assert transcript.provider == "sie"


@needs_sarvam
def test_sarvam_transliterate_and_tts(live: ProviderSet) -> None:
    assert live.transliterator.to_devanagari("namaste")[0]
    assert live.tts.synthesize("नमस्ते", language=Language.HINDI).startswith(b"OggS")


@needs_sarvam
def test_sarvam_stt(live: ProviderSet) -> None:
    transcript = live.stt_primary.transcribe(silent_wav(1.0), "audio/wav", keyterms=["Maggi"])
    assert transcript.provider == "sarvam"
