"""SIE providers: request shapes (real SDK over httpx.MockTransport) and response parsing.

Wire tests build a real ``sie_sdk.SIEClient`` whose transport is an ``httpx.MockTransport``,
so the SDK's own serialisation (JSON for chat, MessagePack for encode/score/extract) runs.
Parsing tests inject a stub SDK object returning recorded result shapes.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
import numpy as np
import pytest
from sie_sdk import RateLimitError, RequestError, ServerError, SIEClient
from sie_sdk._msgpack import packb, unpackb  # the SDK's own wire codec

from thokdesk.domain.enums import Language
from thokdesk.providers import sie as sie_module
from thokdesk.providers.base import ProviderError
from thokdesk.providers.samples import silent_wav, text_pdf, text_png
from thokdesk.providers.sie import (
    SieClient,
    SieEmbedder,
    SieGuard,
    SieImageReader,
    SiePdfReader,
    SieReranker,
    SieSpeechToText,
    SieStructuredLLM,
    SieTextLLM,
)
from thokdesk.providers.sie_client import SieRequestRejected

BASE = "https://sie.test"
Handler = Callable[[httpx.Request], httpx.Response]


def _chat_response(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "c1",
            "object": "chat.completion",
            "created": 1,
            "model": "m",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
        },
    )


def _msgpack(body: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, content=packb(body), headers={"content-type": "application/msgpack"})


def _wire_client(handler: Handler) -> tuple[SieClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    transport = httpx.MockTransport(record)
    sdk = SIEClient(
        BASE,
        api_key="test-key",
        http_client=httpx.Client(base_url=BASE, transport=transport, follow_redirects=False),
    )
    http = httpx.Client(base_url=BASE, transport=transport, headers={"Authorization": "Bearer t"})
    return SieClient(api_key="test-key", base_url=BASE, sdk=sdk, http=http), seen


class StubSdk:
    """Duck-typed stand-in for ``SIEClient``; each method pops a scripted result or error."""

    def __init__(self, **scripts: list[Any]) -> None:
        self.scripts = scripts
        self.calls: list[tuple[str, tuple, dict]] = []

    def _next(self, method: str, args: tuple, kwargs: dict) -> Any:
        self.calls.append((method, args, kwargs))
        outcome = self.scripts[method].pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome(*args) if callable(outcome) else outcome

    def encode(self, *args: Any, **kwargs: Any) -> Any:
        return self._next("encode", args, kwargs)

    def score(self, *args: Any, **kwargs: Any) -> Any:
        return self._next("score", args, kwargs)

    def extract(self, *args: Any, **kwargs: Any) -> Any:
        return self._next("extract", args, kwargs)

    def chat_completions(self, *args: Any, **kwargs: Any) -> Any:
        return self._next("chat_completions", args, kwargs)

    def generate(self, *args: Any, **kwargs: Any) -> Any:
        return self._next("generate", args, kwargs)


def _stub_client(sleeps: list[float] | None = None, **scripts: list[Any]) -> SieClient:
    return SieClient(
        api_key="k",
        base_url=BASE,
        sdk=StubSdk(**scripts),
        sleep=(sleeps.append if sleeps is not None else lambda _s: None),
    )


def _chat(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


# --------------------------------------------------------------------------- wire tests


def test_wire_structured_llm_sends_json_schema_response_format() -> None:
    client, seen = _wire_client(lambda _r: _chat_response('```json\n{"intent": "order"}\n```'))
    schema = {"type": "object", "properties": {"intent": {"type": "string"}}}
    result = SieStructuredLLM(client, "Qwen/Qwen3.8-27B-FP8").generate_json(
        system="Extract.", prompt="2 peti maggi", schema=schema, max_tokens=64
    )
    assert result == {"intent": "order"}
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer test-key"
    assert body["messages"][0] == {"role": "system", "content": "Extract."}
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == schema
    assert (body["max_tokens"], body["temperature"]) == (64, 0.0)


def test_wire_guard_moderates_the_reply_in_the_assistant_turn() -> None:
    raw = "Safety: Unsafe\nCategories: PII\nRefusal: No"
    client, seen = _wire_client(lambda _r: _chat_response(raw))
    verdict = SieGuard(client, "Qwen/Qwen3Guard-Gen-4B").check("mera aadhaar 1234 5678 9012")
    assert (verdict.allowed, verdict.label, verdict.model, verdict.raw) == (
        False,
        "unsafe:pii",
        "Qwen/Qwen3Guard-Gen-4B",
        raw,
    )
    messages = json.loads(seen[0].content)["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["content"] == sie_module.GUARD_CONTEXT
    assert messages[1]["content"] == "mera aadhaar 1234 5678 9012"


def test_wire_embed_and_rerank_use_msgpack_endpoints() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = unpackb(request.content, numeric_arrays=False)
        if request.url.path.startswith("/v1/encode/"):
            dense = np.array([3.0, 4.0], dtype="<f4")
            return _msgpack(
                {"model": "m", "items": [{"dense": {"values": dense}}] * len(body["items"])}
            )
        return _msgpack(
            {
                "model": "m",
                "scores": [
                    {"item_id": "1", "score": 0.92, "rank": 0},
                    {"item_id": "0", "score": 0.08, "rank": 1},
                ],
            }
        )

    client, seen = _wire_client(handler)
    vectors = SieEmbedder(client, "BAAI/bge-m3").embed(["maggi", "parle"], kind="query")
    assert vectors == [[0.6, 0.8], [0.6, 0.8]]
    scores = SieReranker(client, "Qwen/Qwen3-Reranker-4B").rerank("maggi", ["parle-g", "maggi"])
    assert scores == [0.08, 0.92]
    encode_body = unpackb(seen[0].content, numeric_arrays=False)
    assert seen[0].url.path == "/v1/encode/BAAI/bge-m3"
    assert encode_body["params"] == {"output_types": ["dense"], "options": {"is_query": True}}
    score_body = unpackb(seen[1].content, numeric_arrays=False)
    assert score_body["items"] == [{"id": "0", "text": "parle-g"}, {"id": "1", "text": "maggi"}]
    assert "instruction" in score_body


def test_wire_docling_sends_pdf_document_item() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return _msgpack({"model": "docling", "items": [{"data": {"markdown": "| Maggi | 2 |"}}]})

    client, seen = _wire_client(handler)
    pdf = text_pdf(["Maggi 2"])
    assert SiePdfReader(client, "docling").read_pdf(pdf).markdown == "| Maggi | 2 |"
    item = unpackb(seen[0].content, numeric_arrays=False)["items"][0]
    assert seen[0].url.path == "/v1/extract/docling"
    assert item["document"] == {"data": pdf, "format": "pdf"}


def test_wire_transcription_posts_openai_multipart() -> None:
    client, seen = _wire_client(lambda _r: httpx.Response(200, json={"text": " मैगी दो पेटी "}))
    stt = SieSpeechToText(client, "openai/whisper-large-v3-turbo")
    transcript = stt.transcribe(b"OggS...", "audio/ogg; codecs=opus", keyterms=["Maggi", "Parle-G"])
    assert transcript.text == "मैगी दो पेटी"
    assert (transcript.provider, transcript.language) == ("sie", Language.HINDI)
    request = seen[0]
    assert request.url.path == "/v1/audio/transcriptions"
    form = request.content.decode("utf-8", "replace")
    for fragment in (
        'name="model"',
        "openai/whisper-large-v3-turbo",
        'name="language"',
        'filename="voice.ogg"',
        "Maggi, Parle-G",
        "audio/ogg",
    ):
        assert fragment in form


# --------------------------------------------------------------------------- transcription


def test_transcription_retries_429_with_retry_after() -> None:
    responses = iter(
        [
            httpx.Response(429, headers={"retry-after": "2"}),
            httpx.Response(200, json={"text": "ok"}),
        ]
    )
    sleeps: list[float] = []
    transport = httpx.MockTransport(lambda _r: next(responses))
    client = SieClient(
        api_key="k",
        base_url=BASE,
        sdk=StubSdk(),
        http=httpx.Client(base_url=BASE, transport=transport),
        sleep=sleeps.append,
    )
    assert SieSpeechToText(client, "w").transcribe(silent_wav(), "audio/wav").text == "ok"
    assert sleeps == [2.0]


def test_ogg_rejected_without_ffmpeg_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sie_module, "ffmpeg_path", lambda: None)
    client, _ = _wire_client(lambda _r: httpx.Response(400, text="unsupported format ogg"))
    with pytest.raises(SieRequestRejected) as caught:
        SieSpeechToText(client, "w").transcribe(b"OggS-audio", "audio/ogg")
    assert caught.value.status_code == 400


def test_ogg_rejected_is_retried_as_wav_when_ffmpeg_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sie_module, "ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(sie_module, "to_wav_16k_mono", lambda _audio: silent_wav())

    def handler(request: httpx.Request) -> httpx.Response:
        if b"audio/ogg" in request.content:
            return httpx.Response(415, text="ogg not supported")
        return httpx.Response(200, json={"text": "do peti"})

    client, seen = _wire_client(handler)
    transcript = SieSpeechToText(client, "w").transcribe(b"OggS-audio", "audio/ogg")
    assert transcript.text == "do peti"
    assert transcript.raw["converted_to_wav"] is True
    assert b'filename="voice.wav"' in seen[1].content


def test_extract_transport_joins_segments() -> None:
    client = _stub_client(
        extract=[[{"data": {"segments": [{"text": " do peti "}, {"text": "maggi"}]}}]]
    )
    stt = SieSpeechToText(client, "nvidia/parakeet", language=None, transport="extract")
    transcript = stt.transcribe(b"RIFF", "audio/wav", language_hint=Language.ENGLISH)
    assert transcript.text == "do peti maggi"
    assert transcript.language is Language.ENGLISH
    item = client._sdk.calls[0][1][1][0]
    assert item["audio"]["format"] == "wav"


# --------------------------------------------------------------------------- parsing


def test_embed_batches_and_normalises() -> None:
    def vectors(_model: str, items: list[dict]) -> list[dict]:
        return [{"dense": np.array([1.0, 1.0])} for _ in items]

    client = _stub_client(encode=[vectors, vectors])
    result = SieEmbedder(client, "bge").embed([f"sku {i}" for i in range(40)])
    assert len(result) == 40
    assert result[0] == pytest.approx([0.7071, 0.7071], abs=1e-4)
    assert [len(call[1][1]) for call in client._sdk.calls] == [32, 8]
    assert SieEmbedder(_stub_client(), "bge").embed([]) == []


def test_embed_count_mismatch_raises() -> None:
    client = _stub_client(encode=[[{"dense": np.array([1.0])}]])
    with pytest.raises(ProviderError, match="1 of 2"):
        SieEmbedder(client, "bge").embed(["a", "b"])


def test_rerank_missing_score_raises_and_empty_short_circuits() -> None:
    client = _stub_client(score=[{"scores": [{"item_id": "0", "score": 0.5, "rank": 0}]}])
    with pytest.raises(ProviderError, match="no score"):
        SieReranker(client, "r").rerank("q", ["a", "b"])
    assert SieReranker(_stub_client(), "r").rerank("q", []) == []


def test_structured_llm_strips_reasoning_and_validates() -> None:
    schema = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}
    client = _stub_client(
        chat_completions=[
            _chat('<think>n is 2</think>{"n": 2}'),
            _chat('{"n": "two"}'),
            _chat("no"),
        ]
    )
    llm = SieStructuredLLM(client, "qwen")
    assert llm.generate_json(system="s", prompt="p", schema=schema) == {"n": 2}
    with pytest.raises(ProviderError, match="schema"):
        llm.generate_json(system="s", prompt="p", schema=schema)
    with pytest.raises(ProviderError, match="no JSON"):
        llm.generate_json(system="s", prompt="p", schema=schema)


def test_text_llm_reads_content_parts() -> None:
    parts = {
        "choices": [{"message": {"content": [{"type": "text", "text": "Ji, "}, {"text": "ok"}]}}]
    }
    client = _stub_client(chat_completions=[parts, {"choices": []}])
    llm = SieTextLLM(client, "qwen")
    assert llm.generate_text(system="s", prompt="p") == "Ji, ok"
    with pytest.raises(ProviderError):
        llm.generate_text(system="s", prompt="p")


def test_image_reader_extract_entity_and_data() -> None:
    client = _stub_client(
        extract=[
            [{"entities": [{"label": "markdown", "text": "Maggi 2 peti"}]}],
            [{"data": {"markdown": "Parle-G 5"}}],
            [{"entities": []}],
        ]
    )
    reader = SieImageReader(client, "lightonai/LightOnOCR-2-1B")
    png = text_png("Maggi 2 peti")
    assert reader.read_image(png, "image/png").markdown == "Maggi 2 peti"
    assert reader.read_image(png, "image/png").markdown == "Parle-G 5"
    with pytest.raises(ProviderError, match="no OCR text"):
        reader.read_image(png, "image/png")
    sent = client._sdk.calls[0][1][1][0]["images"][0]
    assert sent.startswith(b"\x89PNG")


def test_image_reader_generate_method() -> None:
    client = _stub_client(generate=[{"text": "<think>x</think>मैगी 2 पेटी"}])
    reader = SieImageReader(client, "qwen-vl", method="generate")
    assert reader.read_image(text_png("x"), "image/png").markdown == "मैगी 2 पेटी"
    _, args, kwargs = client._sdk.calls[0]
    assert args[1] == sie_module.OCR_PROMPT
    assert kwargs["images"][0]["format"] == "png"
    assert kwargs["max_new_tokens"] == 2048


def test_pdf_reader_without_markdown_raises() -> None:
    with pytest.raises(ProviderError, match="no markdown"):
        SiePdfReader(_stub_client(extract=[[{"data": {}}]]), "docling").read_pdf(b"%PDF")


# --------------------------------------------------------------------------- client policy


def test_server_error_is_retried_then_succeeds() -> None:
    sleeps: list[float] = []
    client = _stub_client(
        sleeps, chat_completions=[ServerError("boom", status_code=503), _chat("Safety: Safe")]
    )
    assert SieGuard(client, "g").check("namaste").allowed
    assert len(sleeps) == 1


def test_generation_504_is_not_retried_but_encode_504_is() -> None:
    sleeps: list[float] = []
    client = _stub_client(sleeps, chat_completions=[ServerError("timeout", status_code=504)])
    with pytest.raises(ProviderError, match="ServerError"):
        SieTextLLM(client, "qwen").generate_text(system="s", prompt="p")
    assert sleeps == []
    ok = [{"dense": np.array([1.0])}]
    client = _stub_client(sleeps, encode=[ServerError("timeout", status_code=504), ok])
    assert SieEmbedder(client, "bge").embed(["a"]) == [[1.0]]
    assert len(sleeps) == 1


def test_rate_limit_is_retried_with_hint_then_reported() -> None:
    sleeps: list[float] = []
    errors = [RateLimitError("slow down", retry_after=3.0) for _ in range(3)]
    client = _stub_client(sleeps, score=errors)
    with pytest.raises(ProviderError, match="rate-limited"):
        SieReranker(client, "r").rerank("q", ["a"])
    assert sleeps == [3.0, 3.0]


def test_request_error_becomes_rejected_without_retry() -> None:
    sleeps: list[float] = []
    client = _stub_client(sleeps, extract=[RequestError("bad item", status_code=422)])
    with pytest.raises(SieRequestRejected) as caught:
        SiePdfReader(client).read_pdf(b"%PDF")
    assert caught.value.status_code == 422
    assert isinstance(caught.value, ProviderError)
    assert sleeps == []


def test_generation_semaphore_caps_concurrency() -> None:
    active = peak = 0
    lock = threading.Lock()

    def slow_chat(*_args: Any) -> dict[str, Any]:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return _chat("ok")

    sdk = StubSdk(chat_completions=[slow_chat] * 8)
    client = SieClient(api_key="k", base_url=BASE, sdk=sdk, max_generation_in_flight=2)
    llm = SieTextLLM(client, "qwen")
    threads = [
        threading.Thread(target=llm.generate_text, kwargs={"system": "s", "prompt": "p"})
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == 2


def test_provision_timeout_is_passed_to_the_sdk() -> None:
    client = SieClient(
        api_key="k",
        base_url=BASE,
        sdk=StubSdk(extract=[[{"data": {"markdown": "x"}}]]),
        provision_timeout_s=42.0,
    )
    SiePdfReader(client).read_pdf(b"%PDF")
    assert client._sdk.calls[0][2]["provision_timeout_s"] == 42.0
