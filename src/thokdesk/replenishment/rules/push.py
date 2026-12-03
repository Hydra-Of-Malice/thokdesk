"""R5 push detection: hold quantities asked for above the demand-justified need."""

from __future__ import annotations

from thokdesk.replenishment.codes import FindingAction
from thokdesk.replenishment.codes import ReplenishmentReason as R
from thokdesk.replenishment.explain import fmt_qty
from thokdesk.replenishment.models import CompanyAsk, FactValue, ReplenishmentPolicy, RuleFinding
from thokdesk.replenishment.planner import SkuPlan
from thokdesk.replenishment.policy import cover_days
from thokdesk.replenishment.rules.common import finding


def company_ask(
    plan: SkuPlan, ask: CompanyAsk, *, allowed_cases: int, policy: ReplenishmentPolicy
) -> RuleFinding | None:
    """R5: hold any requested cases above the demand-justified quantity; flag a push.

    A push is more than ``push_excess_fraction`` above need, more than ``push_extra_cover_days``
    of extra cover, no recent sales at all, or target language in the request.
    """
    if ask.cases <= allowed_cases:
        return None
    pack = plan.ctx.terms.case_pack
    mean = plan.forecast.adjusted_mean_per_day
    held = ask.cases - allowed_cases
    extra = round(held * pack / mean, 3) if mean > 0 else None
    pct = round(100 * held / allowed_cases, 1) if allowed_cases else None
    push = (
        ask.mentions_target
        or extra is None
        or pct is None
        or extra > policy.push_extra_cover_days
        or pct > 100 * policy.push_excess_fraction
    )
    facts: dict[str, FactValue] = {
        "asked_cases": ask.cases,
        "allowed_cases": allowed_cases,
        "held_cases": held,
        "source": ask.source,
    }
    if extra is not None:
        facts["extra_cover_days"] = extra
    if pct is not None:
        facts["excess_pct"] = pct
    head_en = f"{ask.source} asked for {ask.cases} cases; sales justify {allowed_cases}."
    head_hi = f"{ask.source} ने {ask.cases} केस कहे, बिक्री के हिसाब से {allowed_cases} केस।"
    if not push:
        return finding(
            R.COMPANY_ASK_ABOVE_NEED,
            FindingAction.HOLD_EXCESS,
            facts,
            f"{head_en} {held} extra case(s) held for your decision "
            f"(+{fmt_qty(extra or 0)} days of cover).",
            f"{head_hi} {held} अतिरिक्त केस आपके फ़ैसले के लिए रोके (+{fmt_qty(extra or 0)} दिन का स्टॉक)।",
        )
    en = f"Possible push: {head_en} Holding {held}"
    hi = f"संभावित पुश: {head_hi} {held} केस रोके"
    if extra is None:
        en += ": no recent sales back them"
        hi += ": हाल की बिक्री इन्हें सही नहीं ठहराती"
    else:
        en += f": they add {fmt_qty(extra)} days of cover"
        hi += f": इनसे {fmt_qty(extra)} दिन का ज़्यादा स्टॉक होता"
    if pct is not None:
        en += f" ({fmt_qty(pct)}% above need)"
        hi += f" ({fmt_qty(pct)}% ज़्यादा)"
    en += "."
    hi += "।"
    if ask.mentions_target:
        en += " The request uses target language."
        hi += " संदेश में टारगेट की बात है।"
    m = plan.math
    asked_cover = cover_days(m.inventory_position_pieces + ask.cases * pack, mean)
    if asked_cover is not None and asked_cover > m.cover_cap_days:
        facts["cover_days_if_asked"] = round(asked_cover, 3)
        facts["cap_days"] = m.cover_cap_days
        en += (
            f" {ask.cases} cases would mean {fmt_qty(asked_cover)} days of cover, above the "
            f"{m.cover_cap_days}-day limit."
        )
        hi += (
            f" {ask.cases} केस से स्टॉक {fmt_qty(asked_cover)} दिन का हो जाता, सीमा "
            f"{m.cover_cap_days} दिन है।"
        )
    return finding(R.PUSH_DETECTED, FindingAction.HOLD_EXCESS, facts, en, hi)
