"""VOICE_REPLIES: a voice note is answered with the gated reply spoken as well, on Meta WhatsApp
only, and never with text that did not pass the gate."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.app.support import inbound
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.config import Settings
from thokdesk.domain.enums import InputKind
from thokdesk.domain.messages import GateResult, MediaRef
from thokdesk.domain.world import World

SHOP = "919999900024"
SPOKEN_ORDER = "lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti"


class StubWhatsApp:
    def close(self) -> None:
        pass


@pytest.fixture
def make(settings: Settings, world: World, tmp_path: Path) -> Iterator[Callable[..., Runtime]]:
    built: list[Runtime] = []

    def build(**overrides: Any) -> Runtime:
        values = {"voice_replies": True, "media_dir": str(tmp_path / "media"), **overrides}
        rt = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
        rt.pipeline.outbox.whatsapp = StubWhatsApp()  # type: ignore[union-attr,assignment]
        rt.pipeline.outbox.send = lambda *a, **k: "wamid.test"  # type: ignore[union-attr,method-assign]
        built.append(rt)
        return rt

    yield build
    for rt in built:
        rt.store.close()


def voice(rt: Runtime, text: str, channel: str = "whatsapp") -> list[GateResult]:
    audio = text.encode("utf-8")  # the fake speech-to-text reads the bytes as the transcript
    media = MediaRef(mime_type="audio/ogg", sha256=hashlib.sha256(audio).hexdigest())
    message = inbound(SHOP, None, kind=InputKind.VOICE, media=media, channel=channel)
    return rt.pipeline.handle(message, audio)


def spoken(results: list[GateResult]) -> list[GateResult]:
    return [r for r in results if r.message.audio_path]


def test_a_voice_note_gets_the_gated_read_back_spoken(make: Callable[..., Runtime]) -> None:
    rt = make()
    results = voice(rt, SPOKEN_ORDER)
    [reply] = spoken(results)
    assert reply.released and reply.message.kind == "readback"
    assert Path(reply.message.audio_path or "").read_bytes().startswith(b"OggS")
    tts_texts = [c["text"] for c in rt.pipeline.providers.tts.calls]
    assert tts_texts == [reply.message.text]  # exactly the text that passed the gate


def test_text_messages_and_receipts_stay_text_only(make: Callable[..., Runtime]) -> None:
    rt = make()
    results = rt.pipeline.handle(inbound(SHOP, SPOKEN_ORDER, channel="whatsapp"))
    assert not spoken(results)
    receipts = [r for r in voice(rt, SPOKEN_ORDER) if r.message.kind == "info"]
    assert receipts and not spoken(receipts)


def test_off_by_default_and_off_outside_meta_whatsapp(make: Callable[..., Runtime]) -> None:
    assert not spoken(voice(make(voice_replies=False), SPOKEN_ORDER))
    assert not spoken(voice(make(), SPOKEN_ORDER, channel="webchat"))
    twilio = make()
    twilio.pipeline.settings = twilio.settings.model_copy(update={"whatsapp_provider": "twilio"})
    assert not spoken(voice(twilio, SPOKEN_ORDER))


def test_nothing_is_spoken_while_the_kill_switch_holds_replies(
    make: Callable[..., Runtime],
) -> None:
    rt = make()
    rt.pipeline.set_kill_switch(True, actor="test")
    assert not spoken(voice(rt, SPOKEN_ORDER))
    assert rt.pipeline.providers.tts.calls == []


def test_a_tts_failure_keeps_the_text_reply(make: Callable[..., Runtime]) -> None:
    rt = make()

    def boom(*_: Any, **__: Any) -> bytes:
        raise RuntimeError("tts down")

    rt.pipeline.providers.tts._inner.synthesize = boom  # type: ignore[union-attr]
    results = voice(rt, SPOKEN_ORDER)
    assert [r.message.kind for r in results if r.released and r.message.kind == "readback"]
    assert not spoken(results)
