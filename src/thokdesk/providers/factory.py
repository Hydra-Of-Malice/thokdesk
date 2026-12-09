"""Build the ``ProviderSet`` for a run, and warm its models up.

Arms (``build_providers(settings, arm=...)``):

* ``"default"``: in live mode, Sarvam for speech and narration, SIE for everything else
  (see the providers README). In fake mode (``THOKDESK_PROVIDER_MODE=fake``), all fakes.
* ``"no_sie"``: the default set minus the embedder and reranker, so catalogue matching is
  fuzzy + phonetic only. This is the "without SIE" arm of the matching evaluation; every other
  step is held constant.
* ``"fake"``: all deterministic offline fakes, whatever the mode.

Live mode needs ``SIE_API_KEY``. Without ``SARVAM_API_KEY`` it still runs: SIE Whisper becomes
the only transcript, SIE's LLM narrates, and transliteration and voice replies are off.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable
from typing import Any

from thokdesk.config import Settings
from thokdesk.domain.enums import Language
from thokdesk.providers.base import ProviderError, ProviderSet
from thokdesk.providers.fakes import fake_provider_set
from thokdesk.providers.samples import silent_wav, text_pdf, text_png

ARMS = ("default", "no_sie", "fake")
logger = logging.getLogger(__name__)

_PROBE_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
}

PROBES: dict[str, Callable[[Any], Any]] = {
    "stt_primary": lambda p: p.transcribe(silent_wav(), "audio/wav"),
    "stt_crosscheck": lambda p: p.transcribe(silent_wav(), "audio/wav"),
    "image_reader": lambda p: p.read_image(text_png("Maggi 2 peti\nParle-G 5 dabba"), "image/png"),
    "pdf_reader": lambda p: p.read_pdf(text_pdf(["PO 1", "Maggi Masala 70g x 2 case"])),
    "extractor_llm": lambda p: p.generate_json(
        system="Answer in JSON.", prompt='Return {"ok": true}.', schema=_PROBE_SCHEMA, max_tokens=32
    ),
    "embedder": lambda p: p.embed(["maggi masala 70g"], kind="query"),
    "reranker": lambda p: p.rerank("2 peti maggi", ["Maggi Masala 70g", "Parle-G 100g"]),
    "narrator_llm": lambda p: p.generate_text(
        system="Reply in one short Hinglish sentence.", prompt="Order mil gaya.", max_tokens=32
    ),
    "guard": lambda p: p.check("Aapka order mil gaya. Kal tak delivery ho jayegi."),
    "transliterator": lambda p: p.to_devanagari("aapka order mil gaya"),
    "tts": lambda p: p.synthesize("आपका ऑर्डर मिल गया।", language=Language.HINDI),
    "intent_classifier": lambda p: p.classify("2 peti maggi bhej do", ["order", "greeting"]),
    "pii_finder": lambda p: p.find("Ramesh, Lajpat Nagar", ["person", "address"]),
}
"""One tiny real call per ``ProviderSet`` slot (used by ``warm_up`` and the smoke script)."""


def build_providers(settings: Settings, *, arm: str = "default") -> ProviderSet:
    """The providers for one pipeline run; see the module docstring for the arms."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}; expected one of {ARMS}")
    if arm == "fake" or settings.thokdesk_provider_mode == "fake":
        providers = fake_provider_set()
    else:
        providers = _build_live(settings)
    if arm == "no_sie":
        providers = providers.model_copy(update={"embedder": None, "reranker": None})
    return providers


def _build_live(settings: Settings) -> ProviderSet:
    if not settings.sie_api_key:
        raise ProviderError("live mode needs SIE_API_KEY (or set THOKDESK_PROVIDER_MODE=fake)")
    from thokdesk.providers import sie

    client = sie.SieClient(api_key=settings.sie_api_key, base_url=settings.sie_base_url or None)
    whisper = sie.SieSpeechToText(client, settings.sie_model_stt)
    slots: dict[str, Any] = {
        "stt_primary": whisper,
        "stt_crosscheck": None,
        "image_reader": sie.SieImageReader(client, settings.sie_model_ocr),
        "pdf_reader": sie.SiePdfReader(client, settings.sie_model_pdf),
        "extractor_llm": sie.SieStructuredLLM(client, settings.sie_model_extractor),
        "embedder": sie.SieEmbedder(client, settings.sie_model_embedder),
        "reranker": sie.SieReranker(client, settings.sie_model_reranker),
        "narrator_llm": sie.SieTextLLM(client, settings.sie_model_extractor),
        "guard": sie.SieGuard(client, settings.sie_model_guard),
        "intent_classifier": (
            sie.SieTextClassifier(client, settings.sie_model_intent)
            if settings.sie_model_intent
            else None
        ),
        "pii_finder": (
            sie.SieEntityFinder(client, settings.sie_model_pii) if settings.sie_model_pii else None
        ),
    }
    if settings.sarvam_api_key:
        slots.update(_sarvam_slots(settings), stt_crosscheck=whisper)
    else:
        logger.warning(
            "SARVAM_API_KEY is not set: SIE Whisper is the only transcript, SIE narrates, "
            "and transliteration and voice replies are off"
        )
    return ProviderSet(**slots)


def _sarvam_slots(settings: Settings) -> dict[str, Any]:
    from sarvamai import SarvamAI

    from thokdesk.providers import sarvam

    client = SarvamAI(api_subscription_key=settings.sarvam_api_key, timeout=60.0)
    transliterator = sarvam.SarvamTransliterator(client)
    return {
        "stt_primary": sarvam.SarvamSpeechToText(client, model=settings.sarvam_stt_model),
        "narrator_llm": sarvam.SarvamTextLLM(client, model=settings.sarvam_llm_model),
        "transliterator": transliterator,
        "tts": sarvam.SarvamTextToSpeech(
            client, model=settings.sarvam_tts_model, transliterator=transliterator
        ),
    }


def warm_up(providers: ProviderSet) -> dict[str, float]:
    """Make one tiny call per configured slot, in order; return latency in ms per slot.

    A slot whose call fails maps to ``math.nan`` (and is logged); empty slots are skipped.
    """
    latencies: dict[str, float] = {}
    for slot, probe in PROBES.items():
        provider = getattr(providers, slot)
        if provider is None:
            continue
        started = time.perf_counter()
        try:
            probe(provider)
        except Exception as exc:
            logger.warning("warm-up of %s (%s) failed: %s", slot, provider.name, exc)
            latencies[slot] = math.nan
        else:
            latencies[slot] = (time.perf_counter() - started) * 1000
    return latencies
