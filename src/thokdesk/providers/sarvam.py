"""Sarvam AI implementations: listening (Saaras), speaking (Bulbul), Hinglish phrasing
(sarvam-105b) and transliteration. Call shapes were read from the installed ``sarvamai==0.1.50``.

Every provider takes a ``sarvamai.SarvamAI`` client (thread-safe; built once by the factory).
The SDK itself retries 429/408/409/5xx with ``Retry-After``-aware backoff (``max_retries``);
here we add one retry for network errors and wrap every failure in ``ProviderError``.

Limits that shape the code:

* REST speech-to-text takes at most 30 s of audio. Longer OGG/WAV notes go to the batch job
  API (upload → start → poll → download), which adds a few seconds of polling.
* Keyterms: Saaras v4 only, at most 50 terms of at most 64 characters each.
* Bulbul takes at most 2,500 characters. ``opus`` output needs an 8/16/24/48 kHz sample rate.
  If the bytes come back without an OGG container, they are wrapped with ffmpeg when it is
  installed; otherwise ``ProviderError`` (voice replies are an optional extension).
* sarvam-105b reasons by default and reasoning tokens count toward ``max_tokens``, so
  ``reasoning_effort=None`` turns it off for short phrasing and JSON calls.
"""

from __future__ import annotations

import base64
import binascii
import json
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from thokdesk.domain.enums import Language, Script
from thokdesk.parsing import detect_script
from thokdesk.providers.base import ProviderError, Transcript, Transliterator
from thokdesk.providers.jsonutil import extract_json_object, strip_reasoning, validate_json
from thokdesk.providers.media import audio_duration_s, is_ogg, to_ogg_opus
from thokdesk.providers.retry import call_with_retry

REST_MAX_SECONDS = 30.0
MAX_KEYTERMS = 50
MAX_KEYTERM_CHARS = 64
TTS_MAX_CHARS = 2500
_LANGUAGE_CODE = {Language.HINDI: "hi-IN", Language.HINGLISH: "hi-IN", Language.ENGLISH: "en-IN"}
_EXTENSIONS = {"audio/ogg": ".ogg", "audio/opus": ".ogg", "audio/mpeg": ".mp3", "audio/wav": ".wav"}


def sarvam_call[T](op: str, fn: Callable[[], T], *, attempts: int = 2) -> T:
    """Run a Sarvam SDK call, retrying transport errors once; any failure → ``ProviderError``."""
    try:
        return call_with_retry(
            fn,
            is_retryable=lambda exc: isinstance(exc, httpx.TransportError),
            attempts=attempts,
            label=f"Sarvam {op}",
        )
    except ProviderError:
        raise
    except Exception as exc:  # ApiError subclasses, httpx errors, pydantic validation errors
        status = getattr(exc, "status_code", None)
        detail = getattr(exc, "body", None) or exc
        raise ProviderError(f"Sarvam {op} failed (HTTP {status}): {str(detail)[:300]}") from exc


def clean_keyterms(keyterms: list[str] | None) -> list[str]:
    """Deduplicated, stripped keyterms within Saaras v4's limits (≤ 50 terms, ≤ 64 chars)."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in keyterms or []:
        term = " ".join(raw.split())
        if term and len(term) <= MAX_KEYTERM_CHARS and term.casefold() not in seen:
            seen.add(term.casefold())
            cleaned.append(term)
    return cleaned[:MAX_KEYTERMS]


def _language_from_code(code: str | None) -> Language | None:
    if not code:
        return None
    if code.startswith("hi"):
        return Language.HINDI
    return Language.ENGLISH if code.startswith("en") else None


class SarvamSpeechToText:
    """``SpeechToText`` over Saaras (default ``saaras:v4``, ``codemix`` mode, keyterms).

    ``codemix`` writes Hindi words in Devanagari and English words (brands) in Latin script.
    The response's ``language_probability`` is kept in ``Transcript.raw`` as a confidence signal.
    """

    def __init__(
        self,
        client: Any,
        *,
        model: str = "saaras:v4",
        mode: str = "codemix",
        max_retries: int = 2,
        batch_timeout_s: int = 300,
        poll_interval_s: int = 2,
    ) -> None:
        self._client = client
        self.model = model
        self.name = f"sarvam:{model}"
        self._mode = mode
        self._options = {"max_retries": max_retries}
        self._batch_timeout_s = batch_timeout_s
        self._poll_interval_s = poll_interval_s

    def transcribe(
        self,
        audio: bytes,
        mime_type: str,
        *,
        language_hint: Language | None = None,
        keyterms: list[str] | None = None,
    ) -> Transcript:
        """REST for notes up to 30 s (or of unknown length), the batch API beyond that."""
        started = time.perf_counter()
        terms = clean_keyterms(keyterms) if self.model == "saaras:v4" else []
        language_code = _LANGUAGE_CODE.get(language_hint, "unknown") if language_hint else "unknown"
        duration = audio_duration_s(audio)
        if duration is not None and duration > REST_MAX_SECONDS:
            body = sarvam_call("batch speech-to-text", lambda: self._batch(audio, mime_type, terms))
            route = "batch"
        else:
            body = sarvam_call(
                "speech-to-text", lambda: self._rest(audio, mime_type, language_code, terms)
            )
            route = "rest"
        text = body.get("transcript")
        if not isinstance(text, str):
            raise ProviderError("Sarvam speech-to-text response has no transcript")
        return Transcript(
            text=text.strip(),
            language=_language_from_code(body.get("language_code")),
            provider="sarvam",
            model=self.model,
            latency_ms=(time.perf_counter() - started) * 1000,
            raw={
                "route": route,
                "mode": self._mode,
                "duration_s": duration,
                "keyterms": len(terms),
                "request_id": body.get("request_id"),
                "language_code": body.get("language_code"),
                "language_probability": body.get("language_probability"),
            },
        )

    def _rest(
        self, audio: bytes, mime_type: str, language_code: str, terms: list[str]
    ) -> dict[str, Any]:
        mime = mime_type.split(";")[0].strip() or "audio/ogg"
        extra = {"keyterms": terms} if terms else {}
        response = self._client.speech_to_text.transcribe(
            file=(f"voice{_EXTENSIONS.get(mime, '.ogg')}", audio, mime),
            model=self.model,
            mode=self._mode,
            language_code=language_code,
            request_options=self._options,
            **extra,
        )
        return response.model_dump()

    def _batch(self, audio: bytes, mime_type: str, terms: list[str]) -> dict[str, Any]:
        mime = mime_type.split(";")[0].strip()
        with tempfile.TemporaryDirectory(prefix="thokdesk-stt-") as tmp:
            path = Path(tmp) / f"voice{_EXTENSIONS.get(mime, '.ogg')}"
            path.write_bytes(audio)
            job = self._client.speech_to_text_job.create_job(
                model=self.model, mode=self._mode, keyterms=terms or None
            )
            job.upload_files([str(path)])
            job.start()
            status = job.wait_until_complete(
                poll_interval=self._poll_interval_s, timeout=self._batch_timeout_s
            )
            if str(status.job_state).lower() != "completed":
                raise ProviderError(f"Sarvam batch job ended in state {status.job_state}")
            out = Path(tmp) / "out"
            job.download_outputs(str(out))
            outputs = sorted(out.glob("*.json"))
            if not outputs:
                raise ProviderError("Sarvam batch job produced no output file")
            return json.loads(outputs[0].read_text(encoding="utf-8"))


def _completion_text(response: Any) -> str:
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError) as exc:
        raise ProviderError("Sarvam chat response has no choices") from exc
    if not content:
        raise ProviderError("Sarvam chat response content is empty")
    return strip_reasoning(content)


class SarvamTextLLM:
    """``TextLLM`` over Sarvam chat completions (``sarvam-105b``), reasoning off."""

    def __init__(
        self,
        client: Any,
        *,
        model: str = "sarvam-105b",
        temperature: float = 0.2,
        max_retries: int = 2,
    ) -> None:
        self._client = client
        self.model = model
        self.name = f"sarvam:{model}"
        self._temperature = temperature
        self._options = {"max_retries": max_retries}

    def generate_text(self, *, system: str, prompt: str, max_tokens: int = 400) -> str:
        """The model's reply to ``prompt`` under ``system``."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        return _completion_text(self._chat(messages, max_tokens=max_tokens))

    def _chat(self, messages: list[dict[str, str]], **kwargs: Any) -> Any:
        return sarvam_call(
            "chat",
            lambda: self._client.chat.completions(
                messages=messages,
                model=self.model,
                temperature=self._temperature,
                reasoning_effort=None,
                request_options=self._options,
                **kwargs,
            ),
        )


_JSON_INSTRUCTIONS = (
    "\n\nReply with exactly one JSON object and nothing else (no prose, no Markdown fences). "
    "It must validate against this JSON Schema:\n"
)


class SarvamStructuredLLM(SarvamTextLLM):
    """``StructuredLLM`` over Sarvam chat: the schema goes in the prompt, the reply is validated.

    Sarvam's model page documents no JSON mode, so by default nothing else is sent. The SDK
    does expose ``response_format``; ``json_mode=True`` adds ``{"type": "json_object"}``.
    An invalid reply gets one repair turn listing the errors, then ``ProviderError``.
    """

    def __init__(
        self,
        client: Any,
        *,
        model: str = "sarvam-105b",
        json_mode: bool = False,
        max_retries: int = 2,
    ) -> None:
        super().__init__(client, model=model, temperature=0.0, max_retries=max_retries)
        self._json_mode = json_mode

    def generate_json(
        self, *, system: str, prompt: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> dict[str, Any]:
        """A JSON object matching ``schema``."""
        messages = [
            {"role": "system", "content": system + _JSON_INSTRUCTIONS + json.dumps(schema)},
            {"role": "user", "content": prompt},
        ]
        extra = {"response_format": {"type": "json_object"}} if self._json_mode else {}
        problem = ""
        for _ in range(2):
            text = _completion_text(self._chat(messages, max_tokens=max_tokens, **extra))
            try:
                result = extract_json_object(text)
            except ValueError:
                problem = "the reply contained no JSON object"
            else:
                errors = validate_json(result, schema)
                if not errors:
                    return result
                problem = "; ".join(errors[:5])
            messages += [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": f"That was invalid: {problem}. Send only the fixed JSON.",
                },
            ]
        raise ProviderError(f"Sarvam {self.model} gave no valid JSON: {problem}")


class SarvamTransliterator:
    """``Transliterator`` over Sarvam's transliterate API.

    Roman Hindi is sent as ``hi-IN`` → ``hi-IN``; verified live on 3 Dec 2026:
    "bhaiya 2 peti parle ji bhejo" → "भैया 2 पेटी परले जी भेजो".
    """

    def __init__(self, client: Any, *, max_retries: int = 2) -> None:
        self._client = client
        self.name = "sarvam:transliterate"
        self._options = {"max_retries": max_retries}

    def to_devanagari(self, text: str) -> list[str]:
        """One candidate (the API returns one). Devanagari input is returned unchanged."""
        if not text.strip() or detect_script(text) is Script.DEVANAGARI:
            return [text]
        response = sarvam_call(
            "transliterate",
            lambda: self._client.text.transliterate(
                input=text,
                source_language_code="hi-IN",
                target_language_code="hi-IN",
                numerals_format="international",
                request_options=self._options,
            ),
        )
        return [response.transliterated_text]


class SarvamTextToSpeech:
    """``TextToSpeech`` over Bulbul, returning mono OGG/Opus for a WhatsApp voice note.

    Roman Hinglish degrades Bulbul, so ``HINGLISH`` text is transliterated to Devanagari first
    when a transliterator is given.
    """

    def __init__(
        self,
        client: Any,
        *,
        model: str = "bulbul:v3",
        speaker: str | None = None,
        sample_rate: int = 16_000,
        transliterator: Transliterator | None = None,
        max_retries: int = 2,
    ) -> None:
        self._client = client
        self.model = model
        self.name = f"sarvam:{model}"
        self._speaker = speaker
        self._sample_rate = sample_rate
        self._transliterator = transliterator
        self._options = {"max_retries": max_retries}

    def synthesize(self, text: str, *, language: Language) -> bytes:
        """OGG/Opus bytes for ``text``; ``ProviderError`` above 2,500 characters."""
        if language is Language.HINGLISH and self._transliterator is not None:
            text = self._transliterator.to_devanagari(text)[0]
        if not text.strip() or len(text) > TTS_MAX_CHARS:
            raise ProviderError(f"TTS text must be 1–{TTS_MAX_CHARS} characters")
        extra = {"speaker": self._speaker} if self._speaker else {}
        response = sarvam_call(
            "text-to-speech",
            lambda: self._client.text_to_speech.convert(
                text=text,
                language_code=_LANGUAGE_CODE[language],
                model=self.model,
                output_audio_codec="opus",
                speech_sample_rate=self._sample_rate,
                request_options=self._options,
                **extra,
            ),
        )
        try:
            audio = b"".join(base64.b64decode(chunk, validate=True) for chunk in response.audios)
        except (binascii.Error, ValueError) as exc:
            raise ProviderError("Sarvam TTS returned invalid base64 audio") from exc
        if not audio:
            raise ProviderError("Sarvam TTS returned no audio")
        return audio if is_ogg(audio) else to_ogg_opus(audio)
