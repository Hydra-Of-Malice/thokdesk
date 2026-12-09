"""Small-model routing: the 27B extraction call is skipped only when it cannot matter."""

from __future__ import annotations

from thokdesk.domain.enums import Intent, Language
from thokdesk.extraction import extract
from thokdesk.extraction.router import INTENT_LABELS, route
from thokdesk.parsing import rule_extract
from thokdesk.providers.fakes import FailingProvider, FakeStructuredLLM, FakeTextClassifier

THRESHOLD = 0.85


def _classifier(text: str, intent: Intent, score: float) -> FakeTextClassifier:
    return FakeTextClassifier({text: {INTENT_LABELS[intent]: score}})


def test_confirmation_agreed_by_classifier_skips_the_llm() -> None:
    text = "haan theek hai"
    assert rule_extract(text).intent is Intent.CONFIRM
    llm = FakeStructuredLLM()
    result = extract(
        text,
        llm=llm,
        language=Language.HINGLISH,
        classifier=_classifier(text, Intent.CONFIRM, 0.93),
        route_threshold=THRESHOLD,
    )
    assert result.intent is Intent.CONFIRM
    assert llm.calls == []
    assert any("large model skipped" in note for note in result.notes)


def test_low_classifier_score_keeps_the_llm() -> None:
    text = "haan theek hai"
    llm = FakeStructuredLLM()
    extract(
        text,
        llm=llm,
        language=Language.HINGLISH,
        classifier=_classifier(text, Intent.CONFIRM, 0.5),
        route_threshold=THRESHOLD,
    )
    assert len(llm.calls) == 1


def test_disagreeing_classifier_keeps_the_llm() -> None:
    text = "haan theek hai"
    llm = FakeStructuredLLM()
    extract(
        text,
        llm=llm,
        language=Language.HINGLISH,
        classifier=_classifier(text, Intent.ORDER, 0.97),
        route_threshold=THRESHOLD,
    )
    assert len(llm.calls) == 1


def test_orders_are_never_routed() -> None:
    text = "2 peti maggi 70 gram bhej do"
    base = rule_extract(text)
    decision = route(
        base,
        text,
        classifier=_classifier(text, base.intent, 0.99),
        threshold=THRESHOLD,
        suspected=False,
    )
    assert decision.skip_llm is False


def test_instruction_like_text_is_never_routed() -> None:
    text = "haan theek hai"
    decision = route(
        rule_extract(text),
        text,
        classifier=_classifier(text, Intent.CONFIRM, 0.99),
        threshold=THRESHOLD,
        suspected=True,
    )
    assert decision.skip_llm is False


def test_router_off_without_threshold() -> None:
    text = "haan theek hai"
    llm = FakeStructuredLLM()
    extract(
        text,
        llm=llm,
        language=Language.HINGLISH,
        classifier=_classifier(text, Intent.CONFIRM, 0.99),
    )
    assert len(llm.calls) == 1


def test_classifier_stands_in_when_the_llm_is_down() -> None:
    text = "haan theek hai"
    result = extract(
        text,
        llm=FailingProvider(),
        language=Language.HINGLISH,
        classifier=_classifier(text, Intent.GREETING, 0.95),
        route_threshold=THRESHOLD,
    )
    assert "llm unavailable; rules only" in result.notes
    assert result.intent is Intent.GREETING
