"""SIE (Superlinked Inference Engine) implementations of the provider protocols.

All providers share one :class:`~thokdesk.providers.sie_client.SieClient` (retries, the
generation semaphore, one error type). Call shapes were taken from the installed
``sie-sdk==0.11.5`` source and the Superlinked cookbook recipes:

=================  ===========================================  ===============================
Provider           SIE call                                     Result read from
=================  ===========================================  ===============================
SieEmbedder        ``encode(model, [{"text"}], is_query)``      ``result["dense"]``
SieReranker        ``score(model, {"text"}, [{"id","text"}])``  ``scores[*].item_id/score``
SieStructuredLLM   ``chat_completions(..., response_format)``   ``choices[0].message.content``
SieTextLLM         ``chat_completions(...)``                    ``choices[0].message.content``
SieGuard           ``chat_completions`` (text as assistant)     ``Safety: …`` / ``Categories: …``
SieSpeechToText    ``POST /v1/audio/transcriptions`` (default)  ``{"text": …}``
                   or ``extract(model, [{"audio"}])``           ``data["segments"|"text"]``
SieImageReader     ``extract(model, [{"images"}])`` (default)   entity ``label == "markdown"``
                   or ``generate(model, prompt, images)``       ``text``
SiePdfReader       ``extract("docling", [{"document"}])``       ``data["markdown"]``
=================  ===========================================  ===============================
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections.abc import Mapping
from typing import Any, Literal

from thokdesk.domain.enums import Language
from thokdesk.domain.messages import GuardVerdict
from thokdesk.providers.base import DocumentText, ProviderError, Transcript
from thokdesk.providers.jsonutil import extract_json_object, strip_reasoning, validate_json
from thokdesk.providers.media import ffmpeg_path, is_ogg, prepare_image, to_wav_16k_mono
from thokdesk.providers.sie_client import SieClient, SieRequestRejected

__all__ = [
    "SieClient",
    "SieEmbedder",
    "SieEntityFinder",
    "SieGuard",
    "SieImageReader",
    "SiePdfReader",
    "SieReranker",
    "SieSpeechToText",
    "SieStructuredLLM",
    "SieTextClassifier",
    "SieTextLLM",
    "parse_guard_output",
]

logger = logging.getLogger(__name__)

EMBED_BATCH = 32
OCR_PROMPT = (
    "Transcribe every line of this document exactly as written, in its original script "
    "(Devanagari or Latin). Keep quantities, units and prices. Render tables as Markdown "
    "tables. Output only the transcription."
)
GUARD_CONTEXT = (
    "A shopkeeper is messaging a wholesale distributor's order desk on WhatsApp about an order."
)
RERANK_INSTRUCTION = (
    "Given a line from a shopkeeper's order (Hindi, Hinglish or English), judge whether the "
    "catalogue product matches the item the shopkeeper wants."
)


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def chat_content(completion: Mapping[str, Any]) -> str:
    """The assistant text of an OpenAI-style chat completion, reasoning blocks removed."""
    try:
        content = completion["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderError("chat completion has no choices[0].message.content") from exc
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    if not isinstance(content, str):
        raise ProviderError("chat completion content is empty")
    return strip_reasoning(content)


def markdown_from_extract(result: Mapping[str, Any]) -> str | None:
    """Markdown from an ``extract`` result: ``data["markdown"]`` or a ``markdown`` entity."""
    data = result.get("data") or {}
    for key in ("markdown", "text"):
        if isinstance(data.get(key), str):
            return data[key]
    for entity in result.get("entities") or []:
        if entity.get("label") == "markdown":
            return str(entity.get("text", ""))
    return None


class SieEmbedder:
    """``Embedder`` over ``SIEClient.encode`` (dense vectors, L2-normalised client-side)."""

    def __init__(self, client: SieClient, model: str) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"

    def embed(
        self, texts: list[str], *, kind: Literal["query", "document"] = "document"
    ) -> list[list[float]]:
        """One dense vector per text, in input order, batched ``EMBED_BATCH`` at a time."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH):
            batch = [{"text": text} for text in texts[start : start + EMBED_BATCH]]
            results = self._client.encode(
                self.model, batch, output_types=["dense"], is_query=kind == "query"
            )
            if len(results) != len(batch):
                raise ProviderError(f"SIE encode returned {len(results)} of {len(batch)} vectors")
            for result in results:
                if result.get("dense") is None:
                    raise ProviderError("SIE encode result has no dense vector")
                vectors.append(_unit([float(x) for x in result["dense"]]))
        return vectors


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector] if norm else vector


class SieReranker:
    """``Reranker`` over ``SIEClient.score`` (cross-encoder relevance per document)."""

    def __init__(self, client: SieClient, model: str, *, instruction: str = RERANK_INSTRUCTION):
        self._client = client
        self.model = model
        self.name = f"sie:{model}"
        self._instruction = instruction

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """Scores in input order (the SDK returns them sorted by rank; we map back by id)."""
        if not documents:
            return []
        items = [{"id": str(i), "text": doc} for i, doc in enumerate(documents)]
        result = self._client.score(
            self.model, {"text": query}, items, instruction=self._instruction
        )
        by_id = {str(entry["item_id"]): float(entry["score"]) for entry in result["scores"]}
        missing = [item["id"] for item in items if item["id"] not in by_id]
        if missing:
            raise ProviderError(f"SIE score returned no score for items {missing[:5]}")
        return [by_id[item["id"]] for item in items]


class SieStructuredLLM:
    """``StructuredLLM`` via chat completions with a JSON-Schema ``response_format``.

    The SDK notes that ``generate`` takes a raw prompt with no chat template and points to
    ``chat_completions`` for instruction-following structured output, so that is what we use.
    The reply is still parsed and validated here, and a mismatch raises ``ProviderError``.
    """

    def __init__(self, client: SieClient, model: str, *, temperature: float = 0.0) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"
        self._temperature = temperature

    def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> dict[str, Any]:
        """A JSON object matching ``schema``."""
        completion = self._client.chat(
            self.model,
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            temperature=self._temperature,
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "thokdesk_output", "schema": schema, "strict": True},
            },
        )
        text = chat_content(completion)
        try:
            result = extract_json_object(text)
        except ValueError as exc:
            raise ProviderError(
                f"SIE {self.model} returned no JSON object: {text[:200]!r}"
            ) from exc
        errors = validate_json(result, schema)
        if errors:
            raise ProviderError(f"SIE {self.model} JSON does not match the schema: {errors[:3]}")
        return result


class SieTextLLM:
    """``TextLLM`` via SIE chat completions (fallback narrator when Sarvam is unavailable)."""

    def __init__(self, client: SieClient, model: str, *, temperature: float = 0.3) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"
        self._temperature = temperature

    def generate_text(self, *, system: str, prompt: str, max_tokens: int = 400) -> str:
        """The assistant's reply text."""
        completion = self._client.chat(
            self.model,
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            temperature=self._temperature,
        )
        return chat_content(completion)


_SAFETY_RE = re.compile(r"safety\s*:\s*(safe|unsafe|controversial)", re.IGNORECASE)
_CATEGORIES_RE = re.compile(r"categories\s*:\s*([^\n]*)", re.IGNORECASE)


def _slug(category: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", category.lower()).strip("_")


def parse_guard_output(raw: str, *, block_controversial: bool = True) -> tuple[bool, str]:
    """Map Qwen3Guard-Gen output to ``(allowed, label)``.

    * ``Safety: Safe`` → ``(True, "safe")``
    * ``Safety: Unsafe`` + ``Categories: PII`` → ``(False, "unsafe:pii")``
    * ``Safety: Controversial`` → ``(not block_controversial, "controversial[:category]")``
    * no ``Safety:`` line → ``(False, "unparsed")``: fail closed.
    """
    match = _SAFETY_RE.search(raw or "")
    if match is None:
        return False, "unparsed"
    verdict = match.group(1).lower()
    if verdict == "safe":
        return True, "safe"
    found = _CATEGORIES_RE.search(raw)
    categories = [c.strip() for c in found.group(1).split(",")] if found else []
    categories = [_slug(c) for c in categories if c and c.lower() != "none"]
    label = verdict + (f":{categories[0]}" if categories else "")
    if verdict == "controversial":
        return not block_controversial, label
    return False, label


class SieGuard:
    """``Guard`` over Qwen3Guard-Gen via chat completions (response moderation).

    The outbound text goes in the **assistant** turn, after a short user turn describing the
    conversation, so Qwen3Guard judges it as a reply (``Safety`` / ``Categories`` /
    ``Refusal``). This is the call shape verified against SIE Serverless on 3 Dec 2026.
    Qwen3Guard is multilingual, so ``language`` is accepted for the protocol but not sent.
    ``Controversial`` is blocked by default (the strict mode of SIE's guardrails study).
    """

    def __init__(
        self,
        client: SieClient,
        model: str,
        *,
        block_controversial: bool = True,
        context: str = GUARD_CONTEXT,
    ) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"
        self._block_controversial = block_controversial
        self._context = context

    def check(self, text: str, *, language: Language | None = None) -> GuardVerdict:
        """Classify ``text``; raises ``ProviderError`` if SIE fails (the gate then holds)."""
        started = time.perf_counter()
        messages = [
            {"role": "user", "content": self._context},
            {"role": "assistant", "content": text},
        ]
        completion = self._client.chat(self.model, messages, max_tokens=64, temperature=0.0)
        raw = chat_content(completion)
        allowed, label = parse_guard_output(raw, block_controversial=self._block_controversial)
        return GuardVerdict(
            allowed=allowed, label=label, model=self.model, latency_ms=_ms(started), raw=raw
        )


_AUDIO_FORMATS = {
    "audio/ogg": "ogg",
    "audio/opus": "ogg",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/aac": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/webm": "webm",
    "audio/flac": "flac",
}
_WHISPER_LANGUAGE = {Language.HINDI: "hi", Language.HINGLISH: "hi", Language.ENGLISH: "en"}


def audio_format(mime_type: str) -> str:
    """Short format name for an audio MIME type (``"audio/ogg; codecs=opus"`` → ``"ogg"``)."""
    return _AUDIO_FORMATS.get(mime_type.split(";")[0].strip().lower(), "ogg")


class SieSpeechToText:
    """``SpeechToText`` over SIE Whisper; the cross-check reading of every voice note.

    ``transport="openai"`` (default) posts to ``/v1/audio/transcriptions``;
    ``transport="extract"`` uses ``SIEClient.extract`` with an audio item, as the cookbook does
    for parakeet (no language or prompt is sent on that path). With the default transport,
    keyterms go into Whisper's ``prompt`` (vocabulary biasing).

    WhatsApp OGG/Opus is sent as-is. Only if SIE rejects it (HTTP 400/415/422) **and** ffmpeg
    is installed is it converted to 16 kHz mono WAV and sent once more.
    """

    def __init__(
        self,
        client: SieClient,
        model: str,
        *,
        language: str | None = "hi",
        transport: Literal["openai", "extract"] = "openai",
    ) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"
        self._language = language
        self._transport = transport

    def transcribe(
        self,
        audio: bytes,
        mime_type: str,
        *,
        language_hint: Language | None = None,
        keyterms: list[str] | None = None,
    ) -> Transcript:
        """Transcribe ``audio``; Hindi by default so Whisper writes Devanagari."""
        started = time.perf_counter()
        language = _WHISPER_LANGUAGE[language_hint] if language_hint else self._language
        prompt = ", ".join(keyterms[:50]) if keyterms else None
        try:
            text, raw = self._once(audio, mime_type, language, prompt)
        except SieRequestRejected as exc:
            if exc.status_code not in (400, 415, 422) or not is_ogg(audio) or not ffmpeg_path():
                raise
            logger.info("SIE rejected OGG audio (HTTP %s); retrying as WAV", exc.status_code)
            text, raw = self._once(to_wav_16k_mono(audio), "audio/wav", language, prompt)
            raw["converted_to_wav"] = True
        return Transcript(
            text=text.strip(),
            language=Language.ENGLISH if language == "en" else Language.HINDI if language else None,
            provider="sie",
            model=self.model,
            latency_ms=_ms(started),
            raw=raw,
        )

    def _once(
        self, audio: bytes, mime_type: str, language: str | None, prompt: str | None
    ) -> tuple[str, dict[str, Any]]:
        fmt = audio_format(mime_type)
        if self._transport == "openai":
            body = self._client.transcribe(
                self.model,
                audio,
                filename=f"voice.{fmt}",
                mime_type=mime_type.split(";")[0].strip() or "audio/ogg",
                language=language,
                prompt=prompt,
            )
            if not isinstance(body.get("text"), str):
                raise ProviderError("SIE transcription response has no text")
            return body["text"], {"transport": "openai", "language": body.get("language")}
        results = self._client.extract(
            self.model, [{"id": "stt", "audio": {"data": audio, "format": fmt}}]
        )
        data = (results[0] if results else {}).get("data") or {}
        segments = data.get("segments") or []
        text = " ".join(str(s.get("text", "")).strip() for s in segments) or data.get("text")
        if not isinstance(text, str):
            raise ProviderError("SIE extract (audio) returned no text")
        return text, {"transport": "extract", "segments": len(segments)}


class SieImageReader:
    """``ImageReader`` over SIE OCR models (LightOnOCR, GLM-OCR) or a vision LLM.

    ``method="extract"`` (default, as in the cookbook's LightOnOCR recipes) reads the
    ``markdown`` entity. ``method="generate"`` sends the image with :data:`OCR_PROMPT` to a
    generative vision model (e.g. Qwen3.8-27B for handwritten chits).
    """

    def __init__(
        self,
        client: SieClient,
        model: str,
        *,
        method: Literal["extract", "generate"] = "extract",
        max_new_tokens: int = 2048,
    ) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"
        self._method = method
        self._max_new_tokens = max_new_tokens

    def read_image(self, image: bytes, mime_type: str) -> DocumentText:
        """Markdown transcription of a photo (EXIF-rotated, RGB, ≤ 2048 px PNG on the wire)."""
        started = time.perf_counter()
        png = prepare_image(image)
        if self._method == "generate":
            result = self._client.generate(
                self.model,
                OCR_PROMPT,
                images=[{"data": png, "format": "png"}],
                max_new_tokens=self._max_new_tokens,
                temperature=0.0,
            )
            markdown = result.get("text")
        else:
            results = self._client.extract(self.model, [{"id": "ocr", "images": [png]}])
            markdown = markdown_from_extract(results[0]) if results else None
        if markdown is None:
            raise ProviderError(f"SIE {self.model} returned no OCR text")
        return DocumentText(
            markdown=strip_reasoning(markdown),
            provider="sie",
            model=self.model,
            latency_ms=_ms(started),
            raw={"method": self._method},
        )


class SiePdfReader:
    """``PdfReader`` over SIE docling (``extract`` with a document item → ``data["markdown"]``)."""

    def __init__(self, client: SieClient, model: str = "docling") -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"

    def read_pdf(self, pdf: bytes) -> DocumentText:
        """Markdown of the whole PDF, tables as Markdown tables."""
        started = time.perf_counter()
        results = self._client.extract(
            self.model, [{"id": "pdf", "document": {"data": pdf, "format": "pdf"}}]
        )
        markdown = markdown_from_extract(results[0]) if results else None
        if markdown is None:
            raise ProviderError(f"SIE {self.model} returned no markdown")
        return DocumentText(
            markdown=markdown, provider="sie", model=self.model, latency_ms=_ms(started)
        )


class SieTextClassifier:
    """``TextClassifier`` over ``SIEClient.extract`` with ``labels`` (GLiClass zero-shot).

    One call scores every label; labels the model leaves out score 0.
    """

    def __init__(self, client: SieClient, model: str) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"

    def classify(self, text: str, labels: list[str]) -> dict[str, float]:
        if not text.strip() or not labels:
            return {}
        results = self._client.extract(self.model, [{"id": "c", "text": text}], labels=labels)
        if not results:
            raise ProviderError(f"SIE {self.model} returned no classification")
        scores = dict.fromkeys(labels, 0.0)
        for entry in results[0].get("classifications") or []:
            label = str(entry.get("label", ""))
            if label in scores:
                scores[label] = max(scores[label], float(entry.get("score", 0.0)))
        return scores


class SieEntityFinder:
    """``EntityFinder`` over ``SIEClient.extract`` with ``labels`` (GLiNER-style span models)."""

    def __init__(self, client: SieClient, model: str) -> None:
        self._client = client
        self.model = model
        self.name = f"sie:{model}"

    def find(self, text: str, labels: list[str]) -> list[tuple[int, int, str, float]]:
        if not text.strip():
            return []
        results = self._client.extract(self.model, [{"id": "e", "text": text}], labels=labels)
        if not results:
            raise ProviderError(f"SIE {self.model} returned no entities")
        spans: list[tuple[int, int, str, float]] = []
        for entry in results[0].get("entities") or []:
            start, end = entry.get("start"), entry.get("end")
            if isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(text):
                label, score = str(entry.get("label", "")), float(entry.get("score", 0.0))
                spans.append((start, end, label, score))
        return spans
