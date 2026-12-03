"""Sarvam providers through the real ``sarvamai`` client over ``httpx.MockTransport``."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import httpx
import pytest
from sarvamai import SarvamAI

from thokdesk.domain.enums import Language
from thokdesk.providers import sarvam as sarvam_module
from thokdesk.providers.base import ProviderError
from thokdesk.providers.fakes import FakeTransliterator
from thokdesk.providers.samples import silent_wav
from thokdesk.providers.sarvam import (
    SarvamSpeechToText,
    SarvamStructuredLLM,
    SarvamTextLLM,
    SarvamTextToSpeech,
    SarvamTransliterator,
    clean_keyterms,
)

Handler = Callable[[httpx.Request], httpx.Response]


def _client(handler: Handler) -> tuple[SarvamAI, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(record))
    return SarvamAI(api_subscription_key="test-key", httpx_client=http), seen


def _chat_reply(*contents: str) -> Handler:
    replies = iter(contents)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 1,
                "model": "sarvam-105b",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": next(replies)},
                    }
                ],
            },
        )

    return handler


class TestSpeechToText:
    def test_rest_request_and_transcript(self) -> None:
        body = {
            "request_id": "r1",
            "transcript": " मुझे Maggi दो पेटी चाहिए ",
            "language_code": "hi-IN",
            "language_probability": 0.97,
        }
        client, seen = _client(lambda _r: httpx.Response(200, json=body))
        stt = SarvamSpeechToText(client)
        transcript = stt.transcribe(b"OggS-note", "audio/ogg; codecs=opus", keyterms=["Maggi"])
        assert transcript.text == "मुझे Maggi दो पेटी चाहिए"
        assert (transcript.provider, transcript.model) == ("sarvam", "saaras:v4")
        assert transcript.language is Language.HINDI
        assert transcript.raw["language_probability"] == 0.97
        assert transcript.raw["route"] == "rest"
        request = seen[0]
        assert str(request.url) == "https://api.sarvam.ai/speech-to-text"
        assert request.headers["api-subscription-key"] == "test-key"
        form = request.content.decode("utf-8", "replace")
        for fragment in ("saaras:v4", "codemix", "unknown", '["Maggi"]', 'filename="voice.ogg"'):
            assert fragment in form

    def test_language_hint_and_no_keyterms_on_v3(self) -> None:
        client, seen = _client(lambda _r: httpx.Response(200, json={"transcript": "ok"}))
        SarvamSpeechToText(client, model="saaras:v3").transcribe(
            silent_wav(), "audio/wav", language_hint=Language.HINGLISH, keyterms=["Maggi"]
        )
        form = seen[0].content.decode("utf-8", "replace")
        assert "hi-IN" in form
        assert "Maggi" not in form

    def test_server_error_becomes_provider_error(self) -> None:
        client, _ = _client(lambda _r: httpx.Response(500, json={"error": "down"}))
        with pytest.raises(ProviderError, match="HTTP 500"):
            SarvamSpeechToText(client, max_retries=0).transcribe(silent_wav(), "audio/wav")

    def test_long_audio_goes_to_batch(self, tmp_path: Path) -> None:
        events: list[str] = []

        class Job:
            def upload_files(self, paths: list[str]) -> None:
                events.append(f"upload {Path(paths[0]).suffix}")

            def start(self) -> None:
                events.append("start")

            def wait_until_complete(self, poll_interval: int, timeout: int) -> Any:
                events.append(f"wait {poll_interval}/{timeout}")
                return SimpleNamespace(job_state="Completed")

            def download_outputs(self, out: str) -> None:
                Path(out).mkdir()
                (Path(out) / "voice.wav.json").write_text(
                    json.dumps({"transcript": "lambi list", "language_code": "hi-IN"}),
                    encoding="utf-8",
                )

        def create_job(**kwargs: Any) -> Job:
            events.append(f"create {kwargs['mode']} {kwargs['keyterms']}")
            return Job()

        client = SimpleNamespace(speech_to_text_job=SimpleNamespace(create_job=create_job))
        stt = SarvamSpeechToText(client, poll_interval_s=1, batch_timeout_s=60)
        transcript = stt.transcribe(silent_wav(45), "audio/wav", keyterms=["Parle-G"])
        assert transcript.text == "lambi list"
        assert transcript.raw["route"] == "batch"
        assert events == ["create codemix ['Parle-G']", "upload .wav", "start", "wait 1/60"]

    def test_failed_batch_job_raises(self) -> None:
        job = SimpleNamespace(
            upload_files=lambda _p: None,
            start=lambda: None,
            wait_until_complete=lambda **_k: SimpleNamespace(job_state="Failed"),
        )
        client = SimpleNamespace(speech_to_text_job=SimpleNamespace(create_job=lambda **_k: job))
        with pytest.raises(ProviderError, match="Failed"):
            SarvamSpeechToText(client).transcribe(silent_wav(31), "audio/wav")


def test_clean_keyterms_limits() -> None:
    terms = ["  Maggi ", "maggi", "x" * 65, "", "Parle-G"] + [f"sku{i}" for i in range(60)]
    cleaned = clean_keyterms(terms)
    assert cleaned[:2] == ["Maggi", "Parle-G"]
    assert len(cleaned) == 50
    assert clean_keyterms(None) == []


class TestChat:
    def test_text_llm_turns_reasoning_off(self) -> None:
        client, seen = _client(_chat_reply("<think>short</think>Ji, 2 peti Maggi ₹1,160."))
        text = SarvamTextLLM(client).generate_text(
            system="Phrase it.", prompt="facts", max_tokens=80
        )
        assert text == "Ji, 2 peti Maggi ₹1,160."
        body = json.loads(seen[0].content)
        assert str(seen[0].url) == "https://api.sarvam.ai/v1/chat/completions"
        assert body["reasoning_effort"] is None
        assert (body["model"], body["max_tokens"]) == ("sarvam-105b", 80)
        assert body["messages"][0] == {"role": "system", "content": "Phrase it."}

    def test_empty_content_raises(self) -> None:
        client, _ = _client(_chat_reply(""))
        with pytest.raises(ProviderError, match="empty"):
            SarvamTextLLM(client).generate_text(system="s", prompt="p")


class TestStructured:
    SCHEMA: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"n": {"type": "integer"}},
        "required": ["n"],
    }

    def test_schema_in_prompt_and_repair_turn(self) -> None:
        client, seen = _client(_chat_reply('{"n": "two"}', 'Here: {"n": 2}'))
        llm = SarvamStructuredLLM(client)
        assert llm.generate_json(system="Extract.", prompt="do", schema=self.SCHEMA) == {"n": 2}
        first, second = (json.loads(r.content) for r in seen)
        assert json.dumps(self.SCHEMA) in first["messages"][0]["content"]
        assert "response_format" not in first
        assert second["messages"][-2]["role"] == "assistant"
        assert "expected integer" in second["messages"][-1]["content"]

    def test_gives_up_after_one_repair(self) -> None:
        client, _ = _client(_chat_reply("nope", "still nope"))
        with pytest.raises(ProviderError, match="no JSON object"):
            SarvamStructuredLLM(client).generate_json(system="s", prompt="p", schema=self.SCHEMA)

    def test_json_mode_sends_response_format(self) -> None:
        client, seen = _client(_chat_reply('{"n": 1}'))
        SarvamStructuredLLM(client, json_mode=True).generate_json(
            system="s", prompt="p", schema=self.SCHEMA
        )
        assert json.loads(seen[0].content)["response_format"] == {"type": "json_object"}


class TestTransliterator:
    def test_roman_to_devanagari(self) -> None:
        body = {"transliterated_text": "आपका ऑर्डर मिल गया", "source_language_code": "en-IN"}
        client, seen = _client(lambda _r: httpx.Response(200, json=body))
        assert SarvamTransliterator(client).to_devanagari("aapka order mil gaya") == [
            "आपका ऑर्डर मिल गया"
        ]
        sent = json.loads(seen[0].content)
        assert str(seen[0].url) == "https://api.sarvam.ai/transliterate"
        assert (sent["source_language_code"], sent["target_language_code"]) == ("hi-IN", "hi-IN")

    def test_devanagari_input_is_not_sent(self) -> None:
        client, seen = _client(lambda _r: httpx.Response(500))
        assert SarvamTransliterator(client).to_devanagari("पेटी") == ["पेटी"]
        assert seen == []


class TestTextToSpeech:
    OGG = b"OggS\x00\x02fake-opus"

    def _tts_client(self) -> tuple[SarvamAI, list[httpx.Request]]:
        audio = base64.b64encode(self.OGG).decode()
        return _client(lambda _r: httpx.Response(200, json={"audios": [audio]}))

    def test_requests_opus_and_returns_ogg(self) -> None:
        client, seen = self._tts_client()
        assert SarvamTextToSpeech(client).synthesize("नमस्ते", language=Language.HINDI) == self.OGG
        sent = json.loads(seen[0].content)
        assert str(seen[0].url) == "https://api.sarvam.ai/text-to-speech"
        assert sent["output_audio_codec"] == "opus"
        assert (sent["speech_sample_rate"], sent["language_code"]) == (16000, "hi-IN")
        assert sent["model"] == "bulbul:v3"

    def test_hinglish_is_transliterated_first(self) -> None:
        client, seen = self._tts_client()
        tts = SarvamTextToSpeech(client, transliterator=FakeTransliterator())
        tts.synthesize("namaste ji", language=Language.HINGLISH)
        assert json.loads(seen[0].content)["text"] == "नमस्ते जी"

    def test_non_ogg_without_ffmpeg_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("thokdesk.providers.media.ffmpeg_path", lambda: None)
        raw_opus = base64.b64encode(b"not-an-ogg-container").decode()
        client, _ = _client(lambda _r: httpx.Response(200, json={"audios": [raw_opus]}))
        with pytest.raises(ProviderError, match="ffmpeg"):
            SarvamTextToSpeech(client).synthesize("hello", language=Language.ENGLISH)

    def test_text_length_limits(self) -> None:
        client, seen = self._tts_client()
        tts = SarvamTextToSpeech(client)
        with pytest.raises(ProviderError):
            tts.synthesize("x" * (sarvam_module.TTS_MAX_CHARS + 1), language=Language.ENGLISH)
        with pytest.raises(ProviderError):
            tts.synthesize("   ", language=Language.ENGLISH)
        assert seen == []
