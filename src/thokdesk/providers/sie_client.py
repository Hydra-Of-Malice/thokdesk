"""``SieClient``: a thin wrapper over ``sie_sdk.SIEClient`` plus SIE's OpenAI-style HTTP endpoints.

What it adds on top of the SDK (``sie-sdk==0.11.5``, read from source):

* **Generation concurrency.** SIE Serverless allows 4 generation requests in flight per key
  (``/v1/chat/completions``, ``/v1/generate``). ``chat`` and ``generate`` share a semaphore.
* **Retries.** The SDK already waits through ``429`` and cold-start ``503`` responses (bounded
  by ``provision_timeout_s``). This wrapper also retries ``500/502/503`` server errors and, for
  idempotent calls only, connection errors, with exponential backoff. It retries a
  ``RateLimitError`` once more after the server's ``Retry-After`` hint.
* **One error type.** Every failure is raised as ``ProviderError`` (``SieRequestRejected`` for
  4xx), so callers never import SDK exceptions.
* **Transcription.** The SDK has no transcription method, so :meth:`SieClient.transcribe` posts
  to ``/v1/audio/transcriptions`` (OpenAI-compatible multipart) with ``httpx``.

Thread-safe: the SDK's ``httpx.Client`` and ``threading.BoundedSemaphore`` both are.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
from sie_sdk import (
    ModelLoadFailedError,
    RateLimitError,
    RequestError,
    ResourceExhaustedError,
    ServerError,
    SIEClient,
    SIEConnectionError,
)

from thokdesk.providers import credits
from thokdesk.providers.base import ProviderError
from thokdesk.providers.retry import call_with_retry

SIE_SERVERLESS_URL = "https://api.superlinked.com"  # the SDK's own default
MAX_GENERATION_IN_FLIGHT = 4
_RETRYABLE_STATUS = frozenset({500, 502, 503})


class SieRequestRejected(ProviderError):
    """SIE refused the request (HTTP 4xx); retrying the same request will not help."""

    def __init__(self, message: str, *, status_code: int | None) -> None:
        super().__init__(message)
        self.status_code = status_code


class _RetryableHttp(Exception):
    def __init__(self, status_code: int, retry_after: float | None) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.retry_after = retry_after


def _retry_after_header(response: httpx.Response) -> float | None:
    try:
        return float(response.headers["retry-after"])
    except (KeyError, ValueError):
        return None


def _hint(exc: BaseException) -> float | None:
    value = getattr(exc, "retry_after", None)
    return float(value) if isinstance(value, int | float) else None


def is_retryable_sie_error(exc: BaseException, *, idempotent: bool) -> bool:
    """Whether a retry of the same SIE request is worthwhile (and safe)."""
    if isinstance(exc, ModelLoadFailedError | ResourceExhaustedError):
        return False
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, ServerError):
        if exc.status_code == 504:
            return idempotent  # a 504 on generation may already have run (and been billed)
        return exc.status_code in _RETRYABLE_STATUS
    if isinstance(exc, SIEConnectionError | httpx.TransportError):
        return idempotent
    return isinstance(exc, _RetryableHttp)


class SieClient:
    """Shared SIE access for every ``Sie*`` provider (one instance per API key)."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str | None = None,
        provision_timeout_s: float = 180.0,
        read_timeout_s: float = 120.0,
        attempts: int = 3,
        max_generation_in_flight: int = MAX_GENERATION_IN_FLIGHT,
        sdk: Any | None = None,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = (base_url or SIE_SERVERLESS_URL).rstrip("/")
        self.provision_timeout_s = provision_timeout_s
        self._attempts = attempts
        self._sleep = sleep
        self._generation_slots = threading.BoundedSemaphore(max_generation_in_flight)
        self._sdk = sdk or SIEClient(
            self.base_url,
            api_key=api_key,
            connect_timeout_s=10.0,
            read_timeout_s=read_timeout_s,
        )
        self._http = http or httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(read_timeout_s, connect=10.0),
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        )

    def encode(self, model: str, items: list[dict[str, Any]], **kwargs: Any) -> list[Any]:
        """``SIEClient.encode`` for a list of items (one result per item)."""
        return self._run("encode", model, lambda: self._sdk.encode(model, items, **self._p(kwargs)))

    def score(
        self, model: str, query: dict[str, Any], items: list[dict[str, Any]], **kwargs: Any
    ) -> Any:
        """``SIEClient.score``: reranker scores of ``items`` against ``query``."""
        return self._run(
            "score", model, lambda: self._sdk.score(model, query, items, **self._p(kwargs))
        )

    def extract(self, model: str, items: list[dict[str, Any]], **kwargs: Any) -> list[Any]:
        """``SIEClient.extract`` for a list of items (OCR, docling, audio, schema extraction)."""
        return self._run(
            "extract", model, lambda: self._sdk.extract(model, items, **self._p(kwargs))
        )

    def chat(self, model: str, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        """``SIEClient.chat_completions`` under the generation semaphore."""
        return self._run(
            "chat",
            model,
            lambda: self._sdk.chat_completions(model, messages, **self._p(kwargs)),
            generation=True,
        )

    def generate(self, model: str, prompt: str, **kwargs: Any) -> Any:
        """``SIEClient.generate`` (raw prompt, optional images) under the generation semaphore."""
        return self._run(
            "generate",
            model,
            lambda: self._sdk.generate(model, prompt, **self._p(kwargs)),
            generation=True,
        )

    def transcribe(
        self,
        model: str,
        audio: bytes,
        *,
        filename: str,
        mime_type: str,
        language: str | None = None,
        prompt: str | None = None,
    ) -> dict[str, Any]:
        """POST ``/v1/audio/transcriptions`` (OpenAI-compatible); returns the JSON body."""
        form = {"model": model, "response_format": "json"}
        if language:
            form["language"] = language
        if prompt:
            form["prompt"] = prompt

        def once() -> dict[str, Any]:
            response = self._http.post(
                "/v1/audio/transcriptions",
                data=form,
                files={"file": (filename, audio, mime_type)},
            )
            if response.status_code == 429 or response.status_code >= 500:
                raise _RetryableHttp(response.status_code, _retry_after_header(response))
            if response.status_code >= 400:
                raise SieRequestRejected(
                    f"SIE transcribe ({model}) rejected: HTTP {response.status_code} "
                    f"{response.text[:300]}",
                    status_code=response.status_code,
                )
            body = response.json()
            if not isinstance(body, dict):
                raise ProviderError(f"SIE transcribe ({model}) returned {type(body).__name__}")
            return body

        return self._run("transcribe", model, once)

    def close(self) -> None:
        """Close the HTTP connections."""
        self._http.close()
        if hasattr(self._sdk, "close"):
            self._sdk.close()

    def _p(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        return {"provision_timeout_s": self.provision_timeout_s, **kwargs}

    def _run[T](self, op: str, model: str, fn: Callable[[], T], *, generation: bool = False) -> T:
        def attempt() -> T:
            return call_with_retry(
                fn,
                is_retryable=lambda exc: is_retryable_sie_error(exc, idempotent=not generation),
                retry_after=_hint,
                attempts=self._attempts,
                sleep=self._sleep,
                label=f"SIE {op} ({model})",
            )

        try:
            if generation:
                with self._generation_slots:
                    result = attempt()
            else:
                result = attempt()
        except ProviderError:
            raise
        except RateLimitError as exc:
            raise ProviderError(f"SIE {op} ({model}) rate-limited: {exc}") from exc
        except RequestError as exc:
            raise SieRequestRejected(
                f"SIE {op} ({model}) rejected: {exc}", status_code=exc.status_code
            ) from exc
        except Exception as exc:
            raise ProviderError(f"SIE {op} ({model}) failed: {type(exc).__name__}: {exc}") from exc
        credits.record(credits.credits_in(result))
        return result
