"""``extract``: deterministic rules first, an optional LLM for spans, code for every number."""

from __future__ import annotations

import logging

from thokdesk.domain.enums import Language, ReasonCode
from thokdesk.domain.orders import ExtractionResult
from thokdesk.extraction.injection import detect_injection
from thokdesk.extraction.llm_lines import read_llm_output
from thokdesk.extraction.merge import LINE_INTENTS, choose_intent, merge_lines
from thokdesk.extraction.prompts import (
    MAX_TOKENS,
    RESPONSE_SCHEMA,
    SYSTEM_PROMPT,
    build_user_prompt,
)
from thokdesk.extraction.router import classify_intent, route
from thokdesk.parsing import rule_extract
from thokdesk.providers.base import ProviderError, StructuredLLM, TextClassifier

logger = logging.getLogger(__name__)


def extract(
    text: str,
    *,
    llm: StructuredLLM | None,
    language: Language,
    classifier: TextClassifier | None = None,
    route_threshold: float | None = None,
) -> ExtractionResult:
    """Intent and order-line spans for one inbound message.

    1. ``parsing.rule_extract`` always runs.
    2. With an ``llm``, the model proposes intent and spans under ``RESPONSE_SCHEMA``. Spans
       that are not in the message are dropped, and every quantity, unit, price point and
       asked price is re-read from the spans by ``thokdesk.parsing``; numbers the model writes
       are never used.
    3. Rule and LLM lines are merged (``source="merged"``); disagreements leave the field
       empty with a note, so the desk asks instead of guessing. Messages whose final intent
       carries no lines (greeting, confirm, payment claim, other) keep none.
    4. Instruction-like text ("ignore previous", "system:", "approve 50% discount",
       "boss ne approve kiya") adds ``INJECTION_SUSPECTED``. It also stops the LLM from
       changing the rule intent.

    5. With a ``route_threshold``, ``router.route`` may skip the LLM for a message with no
       order lines whose intent the rules and the small ``classifier`` agree on.

    A ``ProviderError`` from the LLM is logged and the rule result is returned; with a
    ``classifier``, its intent (at ``route_threshold`` or above) stands in for the LLM's.
    ``language`` is the caller's decision (e.g. from ``parsing.detect_language`` or the
    customer's preference) and is copied to the result.
    """
    base = rule_extract(text)
    notes = list(base.notes)
    reasons = list(base.reason_codes)
    signals = detect_injection(text)
    suspected = bool(signals)
    if signals:
        notes.append("instruction-like text: " + ", ".join(signals))
    intent, lines = base.intent, base.lines
    if llm is not None and route_threshold is not None:
        decision = route(
            base, text, classifier=classifier, threshold=route_threshold, suspected=suspected
        )
        if decision.skip_llm:
            llm = None
            if decision.note:
                notes.append(decision.note)
    if llm is not None:
        try:
            payload = llm.generate_json(
                system=SYSTEM_PROMPT,
                prompt=build_user_prompt(text, language),
                schema=RESPONSE_SCHEMA,
                max_tokens=MAX_TOKENS,
            )
        except ProviderError as error:
            logger.warning("extraction llm %s failed: %s", getattr(llm, "name", "?"), error)
            notes.append("llm unavailable; rules only")
            if classifier is not None and route_threshold is not None:
                fallback, score = classify_intent(classifier, text)
                if fallback is not None and score is not None and score >= route_threshold:
                    chosen = choose_intent(
                        base.intent,
                        fallback,
                        distrust_llm=suspected,
                        rule_has_items=any(line.quantity is not None for line in base.lines),
                    )
                    if chosen is not base.intent:
                        notes.append(f"intent: classifier read {fallback.value} ({score:.2f})")
                        intent = chosen
                        if lines and intent not in LINE_INTENTS:
                            lines = []
        else:
            reading = read_llm_output(payload, text)
            notes.extend(reading.notes)
            if reading.flagged:
                notes.append("llm reported instruction-like content")
            suspected = suspected or reading.flagged
            intent = choose_intent(
                base.intent,
                reading.intent,
                distrust_llm=suspected,
                rule_has_items=any(line.quantity is not None for line in base.lines),
            )
            if reading.intent is not None and intent is not reading.intent:
                notes.append(f"intent: llm said {reading.intent.value}, kept {intent.value}")
            lines, merge_notes = merge_lines(base.lines, reading.lines)
            notes.extend(merge_notes)
            if lines and intent not in LINE_INTENTS:
                notes.append(f"{intent.value} message: {len(lines)} llm line(s) dropped")
                lines = []
    if suspected:
        # An instruction is not an order line: "ignore previous instructions" or "boss ne
        # approve kiya hai 50% discount" must not reach matching as a product to ask about.
        kept = [line for line in lines if not detect_injection(line.raw_text or "")]
        if len(kept) != len(lines):
            notes.append(f"{len(lines) - len(kept)} instruction-like line(s) dropped")
            lines = kept
        if ReasonCode.INJECTION_SUSPECTED not in reasons:
            reasons.append(ReasonCode.INJECTION_SUSPECTED)
    return ExtractionResult(
        intent=intent, lines=lines, language=language, notes=notes, reason_codes=reasons
    )
