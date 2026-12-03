"""build_providers arms and modes, and warm_up."""

from __future__ import annotations

import math
from typing import Any

import pytest

from thokdesk.config import Settings
from thokdesk.providers import ARMS, PROBES, build_providers, warm_up
from thokdesk.providers.base import ProviderError, ProviderSet
from thokdesk.providers.fakes import (
    FailingProvider,
    FakeEmbedder,
    FakeImageReader,
    FakeSpeechToText,
    fake_provider_set,
)
from thokdesk.providers.samples import silent_wav, text_png
from thokdesk.providers.sarvam import SarvamSpeechToText, SarvamTextLLM, SarvamTextToSpeech
from thokdesk.providers.sie import (
    SieEmbedder,
    SieGuard,
    SieImageReader,
    SiePdfReader,
    SieReranker,
    SieSpeechToText,
    SieStructuredLLM,
    SieTextLLM,
)

SLOTS = list(ProviderSet.model_fields)


def _settings(**values: Any) -> Settings:
    """Settings that ignore the developer's .env, so tests never see real keys."""
    defaults = {"thokdesk_provider_mode": "fake", "sie_api_key": "", "sarvam_api_key": ""}
    return Settings(_env_file=None, **{**defaults, **values})


def test_fake_mode_default_arm_fills_every_slot_with_fakes() -> None:
    providers = build_providers(_settings())
    assert all(getattr(providers, slot) is not None for slot in SLOTS)
    assert isinstance(providers.embedder, FakeEmbedder)


def test_fake_arm_ignores_live_mode() -> None:
    providers = build_providers(_settings(thokdesk_provider_mode="live"), arm="fake")
    assert providers.guard.name == "fake-guard"


def test_no_sie_arm_drops_only_embedder_and_reranker() -> None:
    providers = build_providers(_settings(), arm="no_sie")
    assert providers.embedder is None and providers.reranker is None
    others = [slot for slot in SLOTS if slot not in ("embedder", "reranker")]
    assert all(getattr(providers, slot) is not None for slot in others)


def test_unknown_arm() -> None:
    with pytest.raises(ValueError, match="unknown arm"):
        build_providers(_settings(), arm="sie_only")
    assert ARMS == ("default", "no_sie", "fake")


def test_live_mode_requires_sie_key() -> None:
    with pytest.raises(ProviderError, match="SIE_API_KEY"):
        build_providers(_settings(thokdesk_provider_mode="live"))


def test_live_mode_with_both_keys_splits_sarvam_and_sie() -> None:
    providers = build_providers(
        _settings(thokdesk_provider_mode="live", sie_api_key="sie-x", sarvam_api_key="sv-x")
    )
    assert isinstance(providers.stt_primary, SarvamSpeechToText)
    assert isinstance(providers.stt_crosscheck, SieSpeechToText)
    assert isinstance(providers.narrator_llm, SarvamTextLLM)
    assert isinstance(providers.tts, SarvamTextToSpeech)
    assert isinstance(providers.image_reader, SieImageReader)
    assert isinstance(providers.pdf_reader, SiePdfReader)
    assert isinstance(providers.extractor_llm, SieStructuredLLM)
    assert isinstance(providers.embedder, SieEmbedder)
    assert isinstance(providers.reranker, SieReranker)
    assert isinstance(providers.guard, SieGuard)
    assert providers.embedder.model == "BAAI/bge-m3"


def test_live_mode_without_sarvam_falls_back_to_sie(caplog: pytest.LogCaptureFixture) -> None:
    providers = build_providers(_settings(thokdesk_provider_mode="live", sie_api_key="sie-x"))
    assert isinstance(providers.stt_primary, SieSpeechToText)
    assert providers.stt_crosscheck is None
    assert isinstance(providers.narrator_llm, SieTextLLM)
    assert providers.transliterator is None and providers.tts is None
    assert "SARVAM_API_KEY" in caplog.text


def test_live_no_sie_arm() -> None:
    settings = _settings(thokdesk_provider_mode="live", sie_api_key="sie-x")
    providers = build_providers(settings, arm="no_sie")
    assert providers.embedder is None and providers.reranker is None
    assert isinstance(providers.guard, SieGuard)


def test_warm_up_times_every_configured_slot() -> None:
    # Media fakes refuse unscripted binary, so script the probe samples.
    probe_png = text_png("Maggi 2 peti\nParle-G 5 dabba")
    providers = fake_provider_set(
        stt_primary=FakeSpeechToText({silent_wav(): ""}),
        stt_crosscheck=FakeSpeechToText({silent_wav(): ""}),
        image_reader=FakeImageReader({probe_png: "Maggi 2 peti"}),
    )
    latencies = warm_up(providers)
    assert list(latencies) == list(PROBES)
    assert set(PROBES) == set(SLOTS)
    assert all(math.isfinite(ms) and ms >= 0 for ms in latencies.values())


def test_warm_up_marks_failures_and_skips_empty_slots() -> None:
    latencies = warm_up(fake_provider_set(guard=FailingProvider(), tts=None))
    assert math.isnan(latencies["guard"])
    assert "tts" not in latencies
    assert math.isfinite(latencies["embedder"])
