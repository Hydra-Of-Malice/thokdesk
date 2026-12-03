"""R1 never auto-send and R2 cash budget: what a person must approve."""

from __future__ import annotations

from thokdesk.replenishment.codes import FindingAction
from thokdesk.replenishment.codes import ReplenishmentReason as R
from thokdesk.replenishment.explain import fmt_inr, fmt_qty
from thokdesk.replenishment.models import FactValue, RuleFinding
from thokdesk.replenishment.planner import SkuPlan
from thokdesk.replenishment.rules.common import finding

# --------------------------------------------------------------------------- R1


def never_auto_send() -> RuleFinding:
    """R1: a PO is only a draft until a person approves it; sending is a separate step."""
    return finding(
        R.NEVER_AUTO_SEND,
        FindingAction.NOTE,
        {},
        "Draft only: nothing is sent to the supplier until a person approves this PO, and "
        "sending is a separate step.",
        "यह सिर्फ़ ड्राफ़्ट है: आपकी मंज़ूरी के बिना सप्लायर को कुछ नहीं भेजा जाएगा, और भेजना अलग कदम है।",
    )


# --------------------------------------------------------------------------- R2


def budget_deferral(
    plan: SkuPlan, *, requested_cases: int, allowed_cases: int, budget_paise: int
) -> RuleFinding:
    """R2: cases deferred because the PO would exceed the cash budget."""
    deferred = requested_cases - allowed_cases
    value = deferred * plan.ctx.terms.price_per_case_paise
    facts: dict[str, FactValue] = {
        "requested_cases": requested_cases,
        "allowed_cases": allowed_cases,
        "deferred_cases": deferred,
        "deferred_paise": value,
        "budget_paise": budget_paise,
    }
    en = (
        f"Cash budget {fmt_inr(budget_paise)}: {deferred} of {requested_cases} case(s) "
        f"({fmt_inr(value)}) deferred to the next order."
    )
    hi = (
        f"नकद बजट {fmt_inr(budget_paise)}: {requested_cases} में से {deferred} केस "
        f"({fmt_inr(value)}) अगले ऑर्डर तक रोके।"
    )
    now = plan.math.cover_days_now
    if now is not None:
        lasts = max(0.0, now)
        facts["cover_days_now"] = lasts
        en += f" Stock now lasts {fmt_qty(lasts)} days, so it may run short."
        hi += f" अभी का स्टॉक {fmt_qty(lasts)} दिन चलेगा, कमी हो सकती है।"
    return finding(R.BUDGET_DEFERRED, FindingAction.HOLD_EXCESS, facts, en, hi)
