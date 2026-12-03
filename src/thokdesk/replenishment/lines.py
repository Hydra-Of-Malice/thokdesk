"""Assemble PO lines and held lines from plans and findings, with English and Hindi reasons.

A line's reason reads in order: the order-up-to arithmetic, each adjustment or rule that touched
the quantity, then what is ordered and what it costs.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from thokdesk.replenishment.codes import ForecastMethod, ReplenishmentReason
from thokdesk.replenishment.explain import (
    backorder_note,
    base_reason,
    confidence_for,
    demand_stopped_note,
    moq_note,
    order_sentence,
    trial_confidence,
    uplift_note,
)
from thokdesk.replenishment.models import (
    HeldLine,
    ReplenishmentPolicy,
    RuleFinding,
    SuggestedPOLine,
)
from thokdesk.replenishment.planner import SkuContext, SkuPlan
from thokdesk.replenishment.policy import cover_days
from thokdesk.replenishment.rules import (
    case_pack_mismatch,
    cover_cap,
    estimated_history,
    expiry_prone,
    new_sku_trial,
    price_hike_prebuy,
)


def unique_codes(codes: Iterable[ReplenishmentReason]) -> list[ReplenishmentReason]:
    """Codes in first-seen order without repeats."""
    return list(dict.fromkeys(codes))


def held_line(
    ctx: SkuContext,
    *,
    requested_by: str,
    requested_cases: int,
    allowed_cases: int,
    findings: Sequence[RuleFinding],
) -> HeldLine:
    """A held quantity with the findings that explain it."""
    return HeldLine(
        sku_id=ctx.sku.sku_id,
        sku_name=ctx.sku.name,
        requested_by=requested_by,
        requested_cases=requested_cases,
        allowed_cases=allowed_cases,
        held_cases=max(0, requested_cases - allowed_cases),
        reason_codes=unique_codes(f.code for f in findings),
        reason_en=" ".join(f.reason_en for f in findings),
        reason_hi=" ".join(f.reason_hi for f in findings),
        findings=list(findings),
    )


def line_findings(
    plan: SkuPlan,
    *,
    cases: int,
    trigger_order_id: str | None,
    budget: RuleFinding | None,
) -> list[RuleFinding]:
    """Notes and rule findings that explain a kept line, in the order a person reads them."""
    m, fd, ctx = plan.math, plan.forecast, plan.ctx
    found: list[RuleFinding] = []
    if m.backorder_pieces and trigger_order_id:
        found.append(backorder_note(m, trigger_order_id))
    if plan.uplift is not None:
        found.append(uplift_note(fd, plan.uplift))
    if fd.method is ForecastMethod.TSB and ctx.history is not None:
        found.append(demand_stopped_note(fd, ctx.history.period_days))
    if 0 < m.need_cases < m.moq_cases:
        found.append(moq_note(m))
    prebuy_kept = max(0, cases - plan.core_cases)
    optional = (
        estimated_history(plan),
        expiry_prone(plan),
        price_hike_prebuy(plan, prebuy_cases=prebuy_kept),
        cover_cap(plan),
        case_pack_mismatch(ctx.sku, ctx.terms),
        budget,
    )
    found.extend(f for f in optional if f is not None)
    return found


def build_line(
    plan: SkuPlan,
    *,
    cases: int,
    budget: RuleFinding | None,
    trigger_order_id: str | None,
    policy: ReplenishmentPolicy,
) -> SuggestedPOLine:
    """A PO line from a plan and the funded case count."""
    terms = plan.ctx.terms
    pieces, total = cases * terms.case_pack, cases * terms.price_per_case_paise
    after = cover_days(
        plan.math.inventory_position_pieces + pieces, plan.forecast.adjusted_mean_per_day
    )
    math = plan.math.model_copy(
        update={"cover_days_after_receipt": round(after, 3) if after is not None else None}
    )
    findings = line_findings(plan, cases=cases, trigger_order_id=trigger_order_id, budget=budget)
    base_en, base_hi = base_reason(plan.forecast, math)
    order_en, order_hi = order_sentence(cases, pieces, total)
    overrides = int(plan.uplift is not None) + int(
        any(f.code is ReplenishmentReason.PRICE_HIKE_PREBUY for f in findings)
    )
    confidence = confidence_for(
        plan.forecast, math, min_history_days=policy.min_history_days, overrides=overrides
    )
    return SuggestedPOLine(
        sku_id=plan.ctx.sku.sku_id,
        sku_name=plan.ctx.sku.name,
        abc_class=plan.ctx.abc,
        cases=cases,
        case_pack=terms.case_pack,
        pieces=pieces,
        price_per_case_paise=terms.price_per_case_paise,
        line_total_paise=total,
        reason_codes=unique_codes([ReplenishmentReason.ORDER_UP_TO, *(f.code for f in findings)]),
        reason_en=" ".join([base_en, *(f.reason_en for f in findings), order_en]),
        reason_hi=" ".join([base_hi, *(f.reason_hi for f in findings), order_hi]),
        confidence=confidence,
        forecast=plan.forecast,
        math=math,
        findings=findings,
    )


def build_trial_line(
    plan: SkuPlan,
    *,
    trial_cases: int,
    cases: int,
    budget: RuleFinding | None,
    policy: ReplenishmentPolicy,
) -> SuggestedPOLine:
    """A cold-start trial line for a new SKU (rule R8): fixed quantity, LOW confidence."""
    ctx, terms = plan.ctx, plan.ctx.terms
    pieces, total = cases * terms.case_pack, cases * terms.price_per_case_paise
    optional = (case_pack_mismatch(ctx.sku, terms), budget)
    findings = [new_sku_trial(ctx, trial_cases, policy), *(f for f in optional if f)]
    order_en, order_hi = order_sentence(cases, pieces, total)
    return SuggestedPOLine(
        sku_id=ctx.sku.sku_id,
        sku_name=ctx.sku.name,
        abc_class=ctx.abc,
        cases=cases,
        case_pack=terms.case_pack,
        pieces=pieces,
        price_per_case_paise=terms.price_per_case_paise,
        line_total_paise=total,
        reason_codes=unique_codes(f.code for f in findings),
        reason_en=" ".join([*(f.reason_en for f in findings), order_en]),
        reason_hi=" ".join([*(f.reason_hi for f in findings), order_hi]),
        confidence=trial_confidence(ctx.history_days),
        findings=findings,
    )
