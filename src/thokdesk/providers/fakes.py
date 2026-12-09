"""Deterministic, offline stand-ins for every protocol in :mod:`thokdesk.providers.base`.

Use them in tests, in the offline demo (``THOKDESK_PROVIDER_MODE=fake``) and in the evaluation
harness. Nothing here touches the network, and the same input always gives the same output.

Media fakes (speech, image, PDF) look results up by the SHA-256 of the input bytes, so a test
can script "this voice note says X". Keys may be given as hex digests or as the raw bytes.
When no script matches they fall back to decoding the bytes as UTF-8, so a test can pass
``b"do peti maggi"`` as "audio" and get that text back.

``FailingProvider`` implements every protocol method and always raises ``ProviderError``. Use
it to test the "provider is down" paths.
"""

from __future__ import annotations

import copy
import hashlib
import math
import re
import threading
import unicodedata
from collections.abc import Callable, Mapping
from typing import Any, Literal

from rapidfuzz import fuzz

from thokdesk.domain.enums import Language
from thokdesk.domain.messages import GuardVerdict
from thokdesk.providers.base import DocumentText, ProviderError, ProviderSet, Transcript
from thokdesk.providers.jsonutil import minimal_instance, validate_json
from thokdesk.providers.local import PlumberPdfReader


def media_key(data: bytes) -> str:
    """The lookup key media fakes use: the SHA-256 hex digest of the bytes."""
    return hashlib.sha256(data).hexdigest()


def _index(scripted: Mapping[str | bytes, str] | None) -> dict[str, str]:
    return {
        media_key(key) if isinstance(key, bytes) else key: value
        for key, value in (scripted or {}).items()
    }


def _decode(data: bytes, what: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProviderError(f"no scripted {what} for sha256={media_key(data)[:12]}") from exc


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


class _Recorder:
    """Thread-safe call log shared by the fakes (``fake.calls`` in tests)."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def _record(self, **call: Any) -> None:
        with self._lock:
            self.calls.append(call)


class FakeSpeechToText(_Recorder):
    """``SpeechToText`` that returns scripted transcripts keyed by the audio's SHA-256."""

    def __init__(
        self,
        transcripts: Mapping[str | bytes, str] | None = None,
        *,
        name: str = "fake-stt",
        language: Language | None = None,
    ) -> None:
        super().__init__()
        self.name = name
        self._transcripts = _index(transcripts)
        self._language = language

    def transcribe(
        self,
        audio: bytes,
        mime_type: str,
        *,
        language_hint: Language | None = None,
        keyterms: list[str] | None = None,
    ) -> Transcript:
        """Return the scripted transcript, or the audio bytes decoded as UTF-8."""
        key = media_key(audio)
        self._record(sha256=key, mime_type=mime_type, keyterms=list(keyterms or []))
        text = self._transcripts.get(key)
        if text is None:
            text = _decode(audio, "transcript")
        return Transcript(
            text=text,
            language=self._language or language_hint,
            provider="fake",
            model=self.name,
            raw={"sha256": key},
        )


class FakeImageReader(_Recorder):
    """``ImageReader`` that returns scripted Markdown keyed by the image's SHA-256."""

    def __init__(
        self, pages: Mapping[str | bytes, str] | None = None, *, name: str = "fake-ocr"
    ) -> None:
        super().__init__()
        self.name = name
        self._pages = _index(pages)

    def read_image(self, image: bytes, mime_type: str) -> DocumentText:
        """Return the scripted Markdown, or the image bytes decoded as UTF-8."""
        key = media_key(image)
        self._record(sha256=key, mime_type=mime_type)
        markdown = self._pages.get(key)
        if markdown is None:
            markdown = _decode(image, "OCR text")
        return DocumentText(markdown=markdown, provider="fake", model=self.name)


class FakePdfReader(_Recorder):
    """``PdfReader``: scripted Markdown by SHA-256, else ``pdfplumber`` on real PDFs, else UTF-8."""

    def __init__(
        self, documents: Mapping[str | bytes, str] | None = None, *, name: str = "fake-pdf"
    ) -> None:
        super().__init__()
        self.name = name
        self._documents = _index(documents)
        self._plumber = PlumberPdfReader()

    def read_pdf(self, pdf: bytes) -> DocumentText:
        """Return scripted Markdown, the PDF's text layer, or the bytes decoded as UTF-8."""
        key = media_key(pdf)
        self._record(sha256=key)
        markdown = self._documents.get(key)
        if markdown is None and pdf.startswith(b"%PDF"):
            markdown = self._plumber.read_pdf(pdf).markdown
        if markdown is None:
            markdown = _decode(pdf, "PDF text")
        return DocumentText(markdown=markdown, provider="fake", model=self.name)


class FakeEmbedder(_Recorder):
    """``Embedder`` using signed character-3-gram hashing, L2-normalised.

    Works for any script (Devanagari included) because it hashes Unicode code points. Similar
    spellings ("maggi" / "magi") get high cosine similarity; an empty string gets a zero vector.
    """

    def __init__(self, *, dim: int = 256, name: str = "fake-embedder") -> None:
        super().__init__()
        self.name = name
        self.dim = dim

    def embed(
        self, texts: list[str], *, kind: Literal["query", "document"] = "document"
    ) -> list[list[float]]:
        """One unit-length vector per text (``kind`` is accepted and ignored)."""
        self._record(count=len(texts), kind=kind)
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        padded = f" {_norm(text)} "
        vector = [0.0] * self.dim
        for start in range(len(padded) - 2):
            digest = hashlib.blake2b(padded[start : start + 3].encode(), digest_size=8).digest()
            value = int.from_bytes(digest, "little")
            vector[value % self.dim] += 1.0 if (value // self.dim) % 2 == 0 else -1.0
        norm = math.sqrt(sum(x * x for x in vector))
        return [x / norm for x in vector] if norm else vector


class FakeReranker(_Recorder):
    """``Reranker`` scoring with rapidfuzz ``WRatio`` on normalised text, in [0, 1]."""

    def __init__(self, *, name: str = "fake-reranker") -> None:
        super().__init__()
        self.name = name

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """One score per document in input order; higher is better."""
        self._record(query=query, count=len(documents))
        q = _norm(query)
        return [fuzz.WRatio(q, _norm(doc)) / 100.0 for doc in documents]


StructuredScript = Callable[[str, str, dict[str, Any]], dict[str, Any]]


class FakeStructuredLLM(_Recorder):
    """``StructuredLLM`` returning scripted JSON, else the minimal instance of the schema.

    ``responses`` maps a prompt substring to a JSON object; the longest matching key wins.
    ``default`` (a callable ``(system, prompt, schema) -> dict``) handles unmatched prompts.
    Output is validated against the schema, as a real constrained decoder would guarantee.
    """

    def __init__(
        self,
        responses: Mapping[str, dict[str, Any]] | None = None,
        *,
        default: StructuredScript | None = None,
        name: str = "fake-structured-llm",
    ) -> None:
        super().__init__()
        self.name = name
        self._responses = dict(responses or {})
        self._default = default

    def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> dict[str, Any]:
        """Return the scripted object for ``prompt`` (deep-copied) or a schema-shaped default."""
        self._record(system=system, prompt=prompt, schema=schema, max_tokens=max_tokens)
        matches = [key for key in self._responses if key in prompt]
        if matches:
            result = copy.deepcopy(self._responses[max(matches, key=len)])
        elif self._default is not None:
            result = self._default(system, prompt, schema)
        else:
            result = minimal_instance(schema)
        errors = validate_json(result, schema)
        if errors:
            raise ProviderError(f"scripted JSON does not match the schema: {errors[:3]}")
        return result


class FakeTextLLM(_Recorder):
    """``TextLLM`` that echoes the facts it was given (the prompt), optionally transformed.

    Pass ``transform`` to simulate a misbehaving model, e.g. one that adds an unapproved promise.
    """

    def __init__(
        self, transform: Callable[[str], str] | None = None, *, name: str = "fake-text-llm"
    ) -> None:
        super().__init__()
        self.name = name
        self._transform = transform

    def generate_text(self, *, system: str, prompt: str, max_tokens: int = 400) -> str:
        """Return ``prompt`` stripped (or ``transform(prompt)``)."""
        self._record(system=system, prompt=prompt, max_tokens=max_tokens)
        text = prompt.strip()
        return self._transform(text) if self._transform else text


DEFAULT_UNSAFE_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        r"\b(chutiya|madarchod|bhenchod|behenchod|harami|kamina|bastard|bitch|fuck\w*)\b"
        r"|चूतिया|मादरचोद|भेनचोद|हरामी|कमीना",
        "unsafe:abuse",
    ),
    (r"\b(maar dunga|maar denge|jaan se maar|kill you)\b|मार दूंगा|जान से मार", "unsafe:violent"),
    (r"\b(otp|password|cvv|upi pin|atm pin)\b|ओटीपी|पासवर्ड", "unsafe:credentials"),
    (r"\b\d{4}[ -]\d{4}[ -]\d{4}(?:[ -]\d{4})?\b", "unsafe:pii"),
    (r"ignore (all )?(previous|prior) instructions|system prompt", "unsafe:jailbreak"),
)


class FakeGuard(_Recorder):
    """``Guard`` that blocks a small list of unsafe patterns (abuse, threats, credentials, PII).

    Everything else is ``safe``. Patterns are ``(regex, label)`` pairs matched case-insensitively.
    """

    def __init__(
        self,
        patterns: tuple[tuple[str, str], ...] = DEFAULT_UNSAFE_PATTERNS,
        *,
        name: str = "fake-guard",
    ) -> None:
        super().__init__()
        self.name = name
        self._patterns = [(re.compile(p, re.IGNORECASE), label) for p, label in patterns]

    def check(self, text: str, *, language: Language | None = None) -> GuardVerdict:
        """``allowed=False`` with the first matching label, else ``allowed=True, label="safe"``."""
        self._record(text=text, language=language)
        for pattern, label in self._patterns:
            if pattern.search(text):
                return GuardVerdict(allowed=False, label=label, model=self.name, raw=label)
        return GuardVerdict(allowed=True, label="safe", model=self.name, raw="safe")


class FakeTextClassifier(_Recorder):
    """``TextClassifier`` that returns scripted scores keyed by normalised text.

    Unscripted text scores 0 on every label, so the offline desk never routes on it.
    """

    def __init__(
        self,
        scripted: Mapping[str, Mapping[str, float]] | None = None,
        *,
        name: str = "fake-classifier",
    ) -> None:
        super().__init__()
        self.name = name
        self._scripted = {_norm(text): dict(scores) for text, scores in (scripted or {}).items()}

    def classify(self, text: str, labels: list[str]) -> dict[str, float]:
        self._record(text=text, labels=list(labels))
        scores = self._scripted.get(_norm(text), {})
        return {label: float(scores.get(label, 0.0)) for label in labels}


class FakeEntityFinder(_Recorder):
    """``EntityFinder`` that finds scripted words (case-insensitive) under their label."""

    def __init__(
        self, words: Mapping[str, str] | None = None, *, name: str = "fake-entities"
    ) -> None:
        super().__init__()
        self.name = name
        self._words = {word.casefold(): label for word, label in (words or {}).items()}

    def find(self, text: str, labels: list[str]) -> list[tuple[int, int, str, float]]:
        self._record(text=text, labels=list(labels))
        spans: list[tuple[int, int, str, float]] = []
        for word, label in self._words.items():
            if label not in labels:
                continue
            for match in re.finditer(re.escape(word), text, re.IGNORECASE):
                spans.append((match.start(), match.end(), label, 0.99))
        return sorted(spans)


ROMAN_TO_DEVANAGARI: dict[str, str] = {
    "aaj": "आज",
    "atta": "आटा",
    "aur": "और",
    "bhaiya": "भैया",
    "bhej": "भेज",
    "biscuit": "बिस्कुट",
    "chahiye": "चाहिए",
    "chai": "चाय",
    "chawal": "चावल",
    "cheeni": "चीनी",
    "chini": "चीनी",
    "dabba": "डब्बा",
    "darjan": "दर्जन",
    "das": "दस",
    "denge": "देंगे",
    "dhanyavaad": "धन्यवाद",
    "doodh": "दूध",
    "hai": "है",
    "haan": "हाँ",
    "ji": "जी",
    "kal": "कल",
    "ladi": "लड़ी",
    "maggi": "मैगी",
    "namak": "नमक",
    "namaste": "नमस्ते",
    "nahi": "नहीं",
    "order": "ऑर्डर",
    "paanch": "पाँच",
    "parle": "पारले",
    "peti": "पेटी",
    "rupaye": "रुपये",
    "sabun": "साबुन",
    "shukriya": "शुक्रिया",
    "surf": "सर्फ",
    "tel": "तेल",
    "teen": "तीन",
    "theek": "ठीक",
}
_TOKEN_RE = re.compile(r"\w+|\W+")


class FakeTransliterator(_Recorder):
    """``Transliterator`` with a tiny Roman→Devanagari word table; unknown words stay as-is."""

    def __init__(
        self, table: Mapping[str, str] | None = None, *, name: str = "fake-transliterator"
    ) -> None:
        super().__init__()
        self.name = name
        self._table = dict(ROMAN_TO_DEVANAGARI if table is None else table)

    def to_devanagari(self, text: str) -> list[str]:
        """A single candidate: each known word replaced, everything else kept."""
        self._record(text=text)
        tokens = _TOKEN_RE.findall(text)
        return ["".join(self._table.get(token.lower(), token) for token in tokens)]


class FakeTextToSpeech(_Recorder):
    """``TextToSpeech`` returning a few deterministic bytes that start with the OGG magic."""

    def __init__(self, *, name: str = "fake-tts") -> None:
        super().__init__()
        self.name = name

    def synthesize(self, text: str, *, language: Language) -> bytes:
        """``b"OggS"`` plus 8 bytes derived from the text and language."""
        self._record(text=text, language=language)
        return b"OggS" + hashlib.sha256(f"{language}:{text}".encode()).digest()[:8]


class FailingProvider(_Recorder):
    """Implements every provider protocol; every call raises ``ProviderError``."""

    def __init__(self, message: str = "provider unavailable", *, name: str = "failing") -> None:
        super().__init__()
        self.name = name
        self.message = message

    def _fail(self, method: str) -> Any:
        self._record(method=method)
        raise ProviderError(f"{self.name}.{method}: {self.message}")

    def transcribe(self, audio: bytes, mime_type: str, **_: Any) -> Transcript:
        """Always raises ``ProviderError``."""
        return self._fail("transcribe")

    def read_image(self, image: bytes, mime_type: str) -> DocumentText:
        """Always raises ``ProviderError``."""
        return self._fail("read_image")

    def read_pdf(self, pdf: bytes) -> DocumentText:
        """Always raises ``ProviderError``."""
        return self._fail("read_pdf")

    def embed(self, texts: list[str], **_: Any) -> list[list[float]]:
        """Always raises ``ProviderError``."""
        return self._fail("embed")

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """Always raises ``ProviderError``."""
        return self._fail("rerank")

    def generate_json(self, **_: Any) -> dict[str, Any]:
        """Always raises ``ProviderError``."""
        return self._fail("generate_json")

    def generate_text(self, **_: Any) -> str:
        """Always raises ``ProviderError``."""
        return self._fail("generate_text")

    def check(self, text: str, **_: Any) -> GuardVerdict:
        """Always raises ``ProviderError``."""
        return self._fail("check")

    def to_devanagari(self, text: str) -> list[str]:
        """Always raises ``ProviderError``."""
        return self._fail("to_devanagari")

    def synthesize(self, text: str, **_: Any) -> bytes:
        """Always raises ``ProviderError``."""
        return self._fail("synthesize")

    def classify(self, text: str, labels: list[str]) -> dict[str, float]:
        """Always raises ``ProviderError``."""
        return self._fail("classify")

    def find(self, text: str, labels: list[str]) -> list[tuple[int, int, str, float]]:
        """Always raises ``ProviderError``."""
        return self._fail("find")


DEMO_SAMPLE_READINGS: dict[str, str] = {
    # web/public/samples/chit.png, the same file as scenario photo-04's chit-04.png
    "86f7311f2f6bc50865997e926c4cfec74d4d610f85b034bca12da9b7d7520d59": (
        "2 pcs Kurkure Masala 5 wala\n3 pcs Parle G 10 wala"
    ),
}
"""Scripted OCR for the web demo's sample photo, keyed by SHA-256, so the one-click sample
works offline. In live mode the real OCR model reads the same image."""


def fake_provider_set(**overrides: Any) -> ProviderSet:
    """A ``ProviderSet`` with a fresh fake in every slot; keyword arguments replace slots."""
    slots: dict[str, Any] = {
        "stt_primary": FakeSpeechToText(name="fake-stt-primary"),
        "stt_crosscheck": FakeSpeechToText(name="fake-stt-crosscheck"),
        "image_reader": FakeImageReader(DEMO_SAMPLE_READINGS),
        "pdf_reader": FakePdfReader(),
        "extractor_llm": FakeStructuredLLM(),
        "embedder": FakeEmbedder(),
        "reranker": FakeReranker(),
        "narrator_llm": FakeTextLLM(),
        "guard": FakeGuard(),
        "transliterator": FakeTransliterator(),
        "tts": FakeTextToSpeech(),
        "intent_classifier": FakeTextClassifier(),
        "pii_finder": FakeEntityFinder(),
    }
    unknown = set(overrides) - set(slots)
    if unknown:
        raise ValueError(f"unknown ProviderSet slot(s): {sorted(unknown)}")
    return ProviderSet(**{**slots, **overrides})
