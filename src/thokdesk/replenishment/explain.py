"""Plain-language explanations in English and Hindi, built only from computed fields.

Formatting is shared with ``rules`` so every number a person reads can be traced to a field of
``OrderMath``, ``ForecastDetail``, ``Confidence`` or a ``RuleFinding.facts`` entry.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from thokdesk.replenishment.codes import (
    ConfidenceLevel,
    DemandPattern,
    DemandSource,
    ForecastMethod,
    ReplenishmentReason,
)
from thokdesk.replenishment.models import (
    Confidence,
    DemandUplift,
    FactValue,
    ForecastDetail,
    OrderMath,
    RuleFinding,
)

_HI_MONTHS = (
    "जनवरी",
    "फ़रवरी",
    "मार्च",
    "अप्रैल",
    "मई",
    "जून",
    "जुलाई",
    "अगस्त",
    "सितंबर",
    "अक्टूबर",
    "नवंबर",
    "दिसंबर",
)
_PATTERN_HI = {
    DemandPattern.SMOOTH: "नियमित बिक्री",
    DemandPattern.ERRATIC: "घटती-बढ़ती बिक्री",
    DemandPattern.INTERMITTENT: "कभी-कभार बिक्री",
    DemandPattern.LUMPY: "कभी-कभार, बड़ी मात्रा में",
    DemandPattern.NO_DEMAND: "बिक्री नहीं",
}
_METHOD_EN = {
    ForecastMethod.SES: "exponential smoothing",
    ForecastMethod.CROSTON: "Croston",
    ForecastMethod.SBA: "SBA",
    ForecastMethod.TSB: "TSB",
    ForecastMethod.NONE: "no forecast",
}
_PATTERN_WEIGHT = {
    DemandPattern.SMOOTH: 1.0,
    DemandPattern.ERRATIC: 0.8,
    DemandPattern.INTERMITTENT: 0.8,
    DemandPattern.LUMPY: 0.6,
    DemandPattern.NO_DEMAND: 0.4,
}
HIGH_SCORE = 0.7
MEDIUM_SCORE = 0.45
OVERRIDE_PENALTY = 0.9
TRIAL_SCORE = 0.3


def fmt_qty(value: float) -> str:
    """Whole numbers without decimals, anything else to one decimal place."""
    rounded = round(value, 1)
    return f"{rounded:.0f}" if rounded == math.floor(rounded) else f"{rounded:.1f}"


def fmt_inr(paise: int) -> str:
    """Rupees with Indian digit grouping, e.g. 30000000 -> "₹3,00,000"."""
    rupees, rest = divmod(abs(paise), 100)
    digits = str(rupees)
    if len(digits) > 3:
        head, groups = digits[:-3], [digits[-3:]]
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        digits = ",".join(groups)
    sign = "-" if paise < 0 else ""
    return f"{sign}₹{digits}" + (f".{rest:02d}" if rest else "")


def fmt_pct(basis_points: int) -> str:
    """Basis points as a percentage, e.g. 800 -> "8%"."""
    return f"{fmt_qty(basis_points / 100)}%"


def fmt_date_en(day: date) -> str:
    """English date, e.g. "22 Dec 2026"."""
    return f"{day.day} {day:%b} {day.year}"


def fmt_date_hi(day: date) -> str:
    """Hindi date, e.g. "22 दिसंबर 2026"."""
    return f"{day.day} {_HI_MONTHS[day.month - 1]} {day.year}"


def note(
    code: ReplenishmentReason, facts: dict[str, FactValue], reason_en: str, reason_hi: str
) -> RuleFinding:
    """A NOTE-level finding: it explains an adjustment and keeps the line in the PO."""
    return RuleFinding(code=code, facts=facts, reason_en=reason_en, reason_hi=reason_hi)


def base_reason(fd: ForecastDetail, m: OrderMath) -> tuple[str, str]:
    """The order-up-to arithmetic as one English and one Hindi paragraph."""
    if fd.pattern is DemandPattern.NO_DEMAND:
        sales_en = f"No sales in {fd.history_days} days of history."
        sales_hi = f"{fd.history_days} दिन के रिकॉर्ड में कोई बिक्री नहीं।"
    else:
        rate = fmt_qty(fd.adjusted_mean_per_day)
        sales_en = (
            f"Sells ~{rate}/day ({fd.pattern}, {_METHOD_EN[fd.method]}, "
            f"{fd.history_days} days of sales)."
        )
        sales_hi = (
            f"रोज़ ~{rate} पीस बिकते हैं ({_PATTERN_HI[fd.pattern]}, {fd.history_days} दिन का रिकॉर्ड)।"
        )
    cycle, safety = fmt_qty(m.cycle_stock_pieces), fmt_qty(m.safety_stock_pieces)
    need_en = (
        f"Cover {m.horizon_days} days ({m.review_days} to next order + {m.lead_days} delivery): "
        f"{cycle} + safety {safety} = {m.order_up_to_pieces} pcs."
    )
    need_hi = (
        f"{m.horizon_days} दिन ({m.review_days} दिन अगले ऑर्डर तक + {m.lead_days} दिन डिलीवरी) "
        f"के लिए {cycle} + सुरक्षा {safety} = {m.order_up_to_pieces} पीस चाहिए।"
    )
    stock_en, stock_hi = f"Stock {m.on_hand_pieces}", f"स्टॉक {m.on_hand_pieces}"
    if m.on_order_pieces:
        stock_en += f" + {m.on_order_pieces} on order"
        stock_hi += f" + रास्ते में {m.on_order_pieces}"
    if m.backorder_pieces:
        stock_en += f" - {m.backorder_pieces} owed to shops"
        stock_hi += f" - दुकानों का बकाया {m.backorder_pieces}"
    if m.on_order_pieces or m.backorder_pieces:
        stock_en += f" = {m.inventory_position_pieces}"
        stock_hi += f" = {m.inventory_position_pieces}"
    stock_en += f" -> need {m.net_need_pieces} pcs -> {m.need_cases} case(s) of {m.case_pack}."
    stock_hi += f" -> {m.net_need_pieces} पीस कम -> {m.need_cases} केस ({m.case_pack} पीस/केस)।"
    return f"{sales_en} {need_en} {stock_en}", f"{sales_hi} {need_hi} {stock_hi}"


def backorder_note(m: OrderMath, order_id: str) -> RuleFinding:
    """Explain that unfilled pieces of the trigger order were added to the need."""
    return note(
        ReplenishmentReason.BACKORDER_ADDED,
        {"backorder_pieces": m.backorder_pieces, "order_id": order_id},
        f"Includes {m.backorder_pieces} pcs short on order {order_id}.",
        f"ऑर्डर {order_id} में {m.backorder_pieces} पीस कम पड़े थे, वे भी जोड़े।",
    )


def uplift_note(fd: ForecastDetail, uplift: DemandUplift) -> RuleFinding:
    """Explain a festival or seasonal uplift as its own line."""
    facts: dict[str, FactValue] = {
        "label": uplift.label,
        "starts_on": uplift.starts_on.isoformat(),
        "ends_on": uplift.ends_on.isoformat(),
        "factor": uplift.factor,
        "mean_per_day": fd.mean_per_day,
        "adjusted_mean_per_day": fd.adjusted_mean_per_day,
    }
    window_en = f"{fmt_date_en(uplift.starts_on)} to {fmt_date_en(uplift.ends_on)}"
    window_hi = f"{fmt_date_hi(uplift.starts_on)} से {fmt_date_hi(uplift.ends_on)}"
    factor = fmt_qty(uplift.factor)
    base, adjusted = fmt_qty(fd.mean_per_day), fmt_qty(fd.adjusted_mean_per_day)
    return note(
        ReplenishmentReason.FESTIVAL_UPLIFT,
        facts,
        f"{uplift.label} ({window_en}): demand x{factor} ({base} -> {adjusted}/day).",
        f"{uplift.label} ({window_hi}) के कारण माँग x{factor} ({base} -> {adjusted} पीस/दिन)।",
    )


def demand_stopped_note(fd: ForecastDetail, period_days: int) -> RuleFinding:
    """Explain why TSB was chosen: the SKU has stopped selling."""
    gap = round((fd.adi or 0.0) * period_days, 1)
    facts: dict[str, FactValue] = {
        "trailing_zero_days": fd.trailing_zero_days,
        "usual_gap_days": gap,
    }
    days, usual = fd.trailing_zero_days, fmt_qty(gap)
    return note(
        ReplenishmentReason.DEMAND_STOPPED,
        facts,
        f"No sale in the last {days} days (usual gap {usual} days): TSB lowers the forecast "
        "when sales stop. Consider returning slow stock.",
        f"पिछले {days} दिन से बिक्री नहीं (आम तौर पर हर {usual} दिन में बिकता था), इसलिए "
        "अनुमान घटाया (TSB)। धीमा माल लौटाने पर विचार करें।",
    )


def moq_note(m: OrderMath) -> RuleFinding:
    """Explain that the company MOQ lifted the case count."""
    return note(
        ReplenishmentReason.MOQ_APPLIED,
        {"moq_cases": m.moq_cases, "need_cases": m.need_cases},
        f"Company minimum is {m.moq_cases} cases, so {m.moq_cases} instead of {m.need_cases}.",
        f"कंपनी का न्यूनतम ऑर्डर {m.moq_cases} केस है, इसलिए {m.need_cases} की जगह {m.moq_cases} केस।",
    )


def order_sentence(cases: int, pieces: int, total_paise: int) -> tuple[str, str]:
    """The closing sentence of a line's reason: what is ordered and what it costs."""
    total = fmt_inr(total_paise)
    return (
        f"Order {cases} case(s) = {pieces} pcs, {total}.",
        f"ऑर्डर: {cases} केस = {pieces} पीस, {total}।",
    )


def confidence_for(
    fd: ForecastDetail, m: OrderMath, *, min_history_days: int, overrides: int
) -> Confidence:
    """Score a line from history length, demand class, forecast spread and overrides.

    ``score = history x pattern x 1 / (1 + spread) x 0.9 ** overrides`` where ``history`` is the
    share of two minimum-history windows covered and ``spread`` is sigma x sqrt(H) / (mean x H).
    Demand estimated from customer summaries is capped at MEDIUM.
    """
    history = min(1.0, fd.history_days / (2 * min_history_days))
    pattern = _PATTERN_WEIGHT[fd.pattern]
    spread: float | None = None
    dispersion = 0.5
    if fd.adjusted_mean_per_day > 0:
        horizon = m.horizon_days
        spread = round(
            fd.adjusted_sigma_per_day * math.sqrt(horizon) / (fd.adjusted_mean_per_day * horizon),
            3,
        )
        dispersion = 1.0 / (1.0 + spread)
    score = round(history * pattern * dispersion * OVERRIDE_PENALTY**overrides, 2)
    level = (
        ConfidenceLevel.HIGH
        if score >= HIGH_SCORE
        else ConfidenceLevel.MEDIUM
        if score >= MEDIUM_SCORE
        else ConfidenceLevel.LOW
    )
    estimated = fd.source is DemandSource.CUSTOMER_HISTORY
    if estimated and level is ConfidenceLevel.HIGH:
        level = ConfidenceLevel.MEDIUM
    basis = f"{fd.history_days} days history, {fd.pattern}"
    if spread is not None:
        basis += f", spread {fmt_qty(spread * 100)}% of forecast"
    if overrides:
        basis += f", {overrides} adjustment(s)"
    if estimated:
        basis += ", estimated demand"
    return Confidence(level=level, score=score, basis=basis, relative_spread=spread)


def trial_confidence(history_days: int) -> Confidence:
    """Fixed LOW confidence for a cold-start trial line."""
    return Confidence(
        level=ConfidenceLevel.LOW,
        score=TRIAL_SCORE,
        basis=f"new SKU, {history_days} days history, trial quantity",
    )


@dataclass(frozen=True)
class PoTotals:
    """The PO-level numbers a summary is rendered from."""

    po_draft_id: str
    supplier_id: str
    lines: int
    cases: int
    total_paise: int
    budget_paise: int | None
    deferred_paise: int
    held: int
    questions: int
    trigger_order_id: str | None
    short_pieces: int


def po_summary(t: PoTotals) -> tuple[str, str]:
    """One-paragraph PO summary in English and Hindi for the approval card."""
    total = fmt_inr(t.total_paise)
    head = f"{t.po_draft_id} to {t.supplier_id}"
    en = f"Draft PO {head}: {t.lines} line(s), {t.cases} cases, {total}."
    hi = f"ड्राफ़्ट PO {t.po_draft_id} ({t.supplier_id}): {t.lines} आइटम, {t.cases} केस, कुल {total}।"
    if t.trigger_order_id and t.short_pieces:
        en = f"Order {t.trigger_order_id} was short by {t.short_pieces} pcs. {en}"
        hi = f"ऑर्डर {t.trigger_order_id} में {t.short_pieces} पीस कम पड़े। {hi}"
    if t.budget_paise is not None:
        budget = fmt_inr(t.budget_paise)
        if t.deferred_paise:
            deferred = fmt_inr(t.deferred_paise)
            en += f" Cash budget {budget}; {deferred} deferred."
            hi += f" नकद बजट {budget}; {deferred} की खरीद अगली बार।"
        else:
            en += f" Within the cash budget {budget}."
            hi += f" नकद बजट {budget} के अंदर।"
    if t.held or t.questions:
        en += f" {t.held} held, {t.questions} question(s)."
        hi += f" {t.held} आइटम रोके, {t.questions} सवाल।"
    en += " Not sent: waiting for your approval."
    hi += " आपकी मंज़ूरी के बिना नहीं भेजा जाएगा।"
    return en, hi
