"""R6 price events: pre-buy before a confirmed hike, pause before a cut or MRP change."""

from __future__ import annotations

from thokdesk.replenishment.codes import FindingAction, PriceEventKind
from thokdesk.replenishment.codes import ReplenishmentReason as R
from thokdesk.replenishment.explain import fmt_date_en, fmt_date_hi, fmt_inr, fmt_pct
from thokdesk.replenishment.models import FactValue, ReplenishmentPolicy, RuleFinding
from thokdesk.replenishment.planner import SkuPlan
from thokdesk.replenishment.rules.common import finding


def price_hike_prebuy(plan: SkuPlan, *, prebuy_cases: int) -> RuleFinding | None:
    """R6: extra cover bought before a confirmed price hike (long-shelf-life SKUs only)."""
    hike = plan.hike
    if hike is None or not plan.prebuy_allowed or prebuy_cases <= 0:
        return None
    saving = round(prebuy_cases * plan.ctx.terms.price_per_case_paise * hike.change_bp / 10_000)
    days = plan.math.prebuy_days
    pct = fmt_pct(hike.change_bp)
    facts: dict[str, FactValue] = {
        "change_pct": hike.change_bp / 100,
        "effective_on": hike.effective_on.isoformat(),
        "prebuy_days": days,
        "prebuy_cases": prebuy_cases,
        "saving_paise": saving,
    }
    return finding(
        R.PRICE_HIKE_PREBUY,
        FindingAction.NOTE,
        facts,
        f"Price rises {pct} on {fmt_date_en(hike.effective_on)}: {prebuy_cases} extra case(s) "
        f"bought before the rise (pre-buy of up to {days} days), saving about "
        f"{fmt_inr(saving)}.",
        f"{fmt_date_hi(hike.effective_on)} से दाम {pct} बढ़ेगा: {prebuy_cases} अतिरिक्त केस अभी "
        f"(ज़्यादा से ज़्यादा {days} दिन का स्टॉक), लगभग {fmt_inr(saving)} की बचत।",
    )


def prebuy_blocked(plan: SkuPlan, policy: ReplenishmentPolicy) -> RuleFinding | None:
    """R6: a price hike is coming but this SKU may not be pre-bought; hold the extra cases."""
    hike = plan.hike
    if hike is None or plan.prebuy_allowed or plan.prebuy_cases <= 0:
        return None
    shelf = plan.ctx.terms.shelf_life_days
    facts: dict[str, FactValue] = {
        "change_pct": hike.change_bp / 100,
        "effective_on": hike.effective_on.isoformat(),
        "prebuy_cases": plan.prebuy_cases,
    }
    if plan.exposure.prone:
        why_en, why_hi = "the SKU is expiry-prone", "एक्सपायरी का जोखिम है"
    elif shelf is None:
        why_en, why_hi = "shelf life is unknown", "शेल्फ़ लाइफ़ पता नहीं"
    else:
        minimum = policy.prebuy_min_shelf_life_days
        facts["shelf_life_days"] = shelf
        facts["prebuy_min_shelf_life_days"] = minimum
        why_en = f"shelf life {shelf} days is below {minimum} days"
        why_hi = f"शेल्फ़ लाइफ़ {shelf} दिन है, {minimum} दिन से कम"
    pct, cases = fmt_pct(hike.change_bp), plan.prebuy_cases
    return finding(
        R.PREBUY_BLOCKED,
        FindingAction.HOLD_EXCESS,
        facts,
        f"Price rises {pct} on {fmt_date_en(hike.effective_on)}, but no pre-buy: {why_en}. "
        f"{cases} extra case(s) held.",
        f"{fmt_date_hi(hike.effective_on)} से दाम {pct} बढ़ेगा, पर पहले-से-खरीद नहीं: "
        f"{why_hi}। {cases} अतिरिक्त केस रोके।",
    )


def price_drop_pause(plan: SkuPlan) -> RuleFinding | None:
    """R6: a confirmed price cut or MRP change pauses buying; ask the person."""
    event = plan.price_drop
    if event is None or plan.wanted_cases == 0:
        return None
    cases, name = plan.wanted_cases, plan.ctx.sku.name
    facts: dict[str, FactValue] = {
        "change_pct": event.change_bp / 100,
        "effective_on": event.effective_on.isoformat(),
        "wanted_cases": cases,
    }
    day_en, day_hi = fmt_date_en(event.effective_on), fmt_date_hi(event.effective_on)
    if event.kind is PriceEventKind.CUT:
        pct = fmt_pct(event.change_bp)
        en = (
            f"Price falls {pct} on {day_en}: buying paused so you do not pay the old rate "
            f"({cases} case(s) held)."
        )
        hi = f"{day_hi} से दाम {pct} घटेगा: पुराने रेट पर खरीद रोकी ({cases} केस रोके)।"
    else:
        en = (
            f"MRP changes on {day_en}: buying paused until new-MRP stock is available "
            f"({cases} case(s) held)."
        )
        hi = f"{day_hi} से MRP बदलेगा: नए MRP वाला माल आने तक खरीद रोकी ({cases} केस रोके)।"
    return finding(
        R.PRICE_DROP_PAUSE,
        FindingAction.HOLD_LINE,
        facts,
        en,
        hi,
        question_en=f"Buy {cases} case(s) of {name} now, or wait for {day_en}?",
        question_hi=f"{name} के {cases} केस अभी मंगाएँ या {day_hi} तक रुकें?",
    )
