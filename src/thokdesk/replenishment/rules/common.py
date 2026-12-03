"""Shared helper for building rule findings."""

from __future__ import annotations

from thokdesk.replenishment.codes import FindingAction, ReplenishmentReason
from thokdesk.replenishment.models import FactValue, RuleFinding


def finding(
    code: ReplenishmentReason,
    action: FindingAction,
    facts: dict[str, FactValue],
    reason_en: str,
    reason_hi: str,
    *,
    question_en: str | None = None,
    question_hi: str | None = None,
) -> RuleFinding:
    """Build a finding; questions are optional."""
    return RuleFinding(
        code=code,
        action=action,
        facts=facts,
        reason_en=reason_en,
        reason_hi=reason_hi,
        question_en=question_en,
        question_hi=question_hi,
    )
