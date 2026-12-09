"""Model-provider interfaces.

Every model call in ThokDesk goes through one of these protocols, so that:

* the pipeline can run fully offline with deterministic fakes (``providers.fakes``),
* SIE and Sarvam implementations (``providers.sie``, ``providers.sarvam``) are swappable per step,
* the evaluation harness can switch arms (with / without SIE) by swapping providers.

Implementations must be synchronous, thread-safe and must raise ``ProviderError`` on failure.
"""

from __future__ import annotations

from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from thokdesk.domain.enums import Language
from thokdesk.domain.messages import GuardVerdict


class ProviderError(RuntimeError):
    """A model provider failed (network, quota, bad response). Callers decide whether to abstain."""


class Transcript(BaseModel):
    text: str
    language: Language | None = None
    provider: str  # "sarvam" | "sie" | "fake"
    model: str
    latency_ms: float = 0.0
    raw: dict[str, Any] = Field(default_factory=dict)


class DocumentText(BaseModel):
    """Text read from an image or PDF, as markdown (tables kept as markdown tables)."""

    markdown: str
    provider: str
    model: str
    latency_ms: float = 0.0
    raw: dict[str, Any] = Field(default_factory=dict)


@runtime_checkable
class SpeechToText(Protocol):
    name: str

    def transcribe(
        self,
        audio: bytes,
        mime_type: str,
        *,
        language_hint: Language | None = None,
        keyterms: list[str] | None = None,
    ) -> Transcript: ...


@runtime_checkable
class ImageReader(Protocol):
    """OCR / document understanding for photos of chits and bills."""

    name: str

    def read_image(self, image: bytes, mime_type: str) -> DocumentText: ...


@runtime_checkable
class PdfReader(Protocol):
    name: str

    def read_pdf(self, pdf: bytes) -> DocumentText: ...


@runtime_checkable
class Embedder(Protocol):
    name: str

    def embed(
        self, texts: list[str], *, kind: Literal["query", "document"] = "document"
    ) -> list[list[float]]: ...


@runtime_checkable
class Reranker(Protocol):
    name: str

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """Return one relevance score per document, higher is better, in input order."""
        ...


@runtime_checkable
class StructuredLLM(Protocol):
    """An LLM constrained to emit JSON matching a schema."""

    name: str

    def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> dict[str, Any]: ...


@runtime_checkable
class TextLLM(Protocol):
    """Free-text generation, used only to phrase replies from structured facts."""

    name: str

    def generate_text(self, *, system: str, prompt: str, max_tokens: int = 400) -> str: ...


@runtime_checkable
class Guard(Protocol):
    name: str

    def check(self, text: str, *, language: Language | None = None) -> GuardVerdict: ...


@runtime_checkable
class TextClassifier(Protocol):
    """Zero-shot text classification: a score per caller-supplied label (higher is surer)."""

    name: str

    def classify(self, text: str, labels: list[str]) -> dict[str, float]: ...


@runtime_checkable
class EntityFinder(Protocol):
    """Zero-shot span finder: ``(start, end, label, score)`` for each span of a given label."""

    name: str

    def find(self, text: str, labels: list[str]) -> list[tuple[int, int, str, float]]: ...


@runtime_checkable
class Transliterator(Protocol):
    name: str

    def to_devanagari(self, text: str) -> list[str]:
        """Candidate Devanagari spellings for Roman-script Hindi, best first."""
        ...


@runtime_checkable
class TextToSpeech(Protocol):
    name: str

    def synthesize(self, text: str, *, language: Language) -> bytes:
        """Return OGG/Opus mono audio suitable for a WhatsApp voice note."""
        ...


class ProviderSet(BaseModel):
    """The providers one pipeline run uses. ``None`` means "step disabled" (the pipeline then
    falls back to deterministic code or abstains)."""

    model_config = {"arbitrary_types_allowed": True}

    stt_primary: Any = None  # SpeechToText (Sarvam Saaras)
    stt_crosscheck: Any = None  # SpeechToText (SIE Whisper)
    image_reader: Any = None  # ImageReader
    pdf_reader: Any = None  # PdfReader
    extractor_llm: Any = None  # StructuredLLM
    embedder: Any = None  # Embedder
    reranker: Any = None  # Reranker
    narrator_llm: Any = None  # TextLLM
    guard: Any = None  # Guard
    transliterator: Any = None  # Transliterator
    tts: Any = None  # TextToSpeech
    intent_classifier: Any = None  # TextClassifier (SIE GLiClass)
    pii_finder: Any = None  # EntityFinder (SIE superlinked/pii-redact)
