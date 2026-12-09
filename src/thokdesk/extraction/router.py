"""Small-model routing: skip the 27B extraction call when it cannot change the outcome.

The extraction LLM (Qwen3.8-27B on SIE) proposes an intent and order-line spans. For messages
that carry no order lines, a confirmation ("haan theek hai"), a greeting or a payment claim,
its spans are thrown away and its intent only matters when it disagrees with the rules. A
zero-shot classifier (GLiClass on SIE, about 2 credits and half a second) gives an independent
second reading of the intent. When the rules and the classifier agree on such an intent, the
desk skips the large model.

The router never sets a number and never decides an order: it only decides whether one model
call is needed. A payment claim is sticky in ``merge.choose_intent`` (the LLM cannot change it)
and keeps no lines, so it is routed on the rules alone.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from thokdesk.domain.enums import Intent
from thokdesk.domain.orders import ExtractionResult
from thokdesk.providers.base import ProviderError, TextClassifier

logger = logging.getLogger(__name__)

INTENT_LABELS: dict[Intent, str] = {
    Intent.ORDER: "product order with quantities",
    Intent.CONFIRM: "short yes or okay reply",
    Intent.GREETING: "greeting",
    Intent.PAYMENT_CLAIM: "payment confirmation",
    Intent.ENQUIRY: "question",
}
"""The five kinds of message the classifier tells apart, as plain-English labels. Chosen on
``eval/datasets/router.jsonl`` against other label sets: fewer, shorter labels scored the
short Hinglish replies best (``eval/runs/intent-router.md``). Price asks, changes and
cancellations are left to the rules, whose cue words for them are sticky."""

ROUTABLE = frozenset({Intent.CONFIRM, Intent.GREETING, Intent.PAYMENT_CLAIM})
"""Intents that keep no order lines, so the large model's spans would be dropped anyway."""

RULES_ONLY = frozenset({Intent.PAYMENT_CLAIM})
"""Routable on the rules alone: sticky in ``choose_intent`` and keeps no lines."""


@dataclass(frozen=True, slots=True)
class Route:
    """Whether the large model is skipped, and the evidence for the choice."""

    skip_llm: bool
    classifier_intent: Intent | None = None
    classifier_score: float | None = None
    note: str | None = None


def classify_intent(classifier: TextClassifier, text: str) -> tuple[Intent | None, float | None]:
    """The classifier's top intent and score, or ``(None, None)`` when it fails."""
    labels = list(INTENT_LABELS.values())
    try:
        scores = classifier.classify(text, labels)
    except ProviderError as error:
        logger.warning("intent classifier %s failed: %s", getattr(classifier, "name", "?"), error)
        return None, None
    if not scores:
        return None, None
    best = max(INTENT_LABELS, key=lambda intent: scores.get(INTENT_LABELS[intent], 0.0))
    return best, float(scores.get(INTENT_LABELS[best], 0.0))


def route(
    base: ExtractionResult,
    text: str,
    *,
    classifier: TextClassifier | None,
    threshold: float,
    suspected: bool,
) -> Route:
    """Decide whether the extraction LLM is needed for this message.

    Skips only when nothing suggests an order: the rules found no item lines, no instruction-
    like text was seen, and the rule intent is a no-line intent that either needs no second
    reading (payment claim) or that the classifier confirms at ``threshold`` or above.
    """
    if suspected or base.intent not in ROUTABLE or base.lines:
        return Route(skip_llm=False)
    if base.intent in RULES_ONLY:
        return Route(
            skip_llm=True,
            note=f"router: rules read {base.intent.value}; large model skipped",
        )
    if classifier is None:
        return Route(skip_llm=False)
    intent, score = classify_intent(classifier, text)
    if intent is base.intent and score is not None and score >= threshold:
        return Route(
            skip_llm=True,
            classifier_intent=intent,
            classifier_score=score,
            note=(
                f"router: rules and classifier agree on {intent.value} ({score:.2f}); "
                "large model skipped"
            ),
        )
    return Route(skip_llm=False, classifier_intent=intent, classifier_score=score)
