"""R7 data quality (ask instead of guessing) and R8 new or discontinued SKUs."""

from __future__ import annotations

from thokdesk.domain import Sku
from thokdesk.replenishment.codes import DemandSource, FindingAction
from thokdesk.replenishment.codes import ReplenishmentReason as R
from thokdesk.replenishment.models import (
    CompanyAsk,
    FactValue,
    ReplenishmentPolicy,
    RuleFinding,
    SupplierTerms,
)
from thokdesk.replenishment.planner import SkuContext, SkuPlan
from thokdesk.replenishment.rules.common import finding

# --------------------------------------------------------------------------- R7


def low_history(plan: SkuPlan, policy: ReplenishmentPolicy) -> RuleFinding | None:
    """R7: too little sales history to trust a forecast. Ask instead of guessing."""
    ctx = plan.ctx
    if ctx.terms.new_launch or ctx.history_days >= policy.min_history_days:
        return None
    if plan.wanted_cases == 0 and ctx.backorder_pieces == 0:
        return None
    days, minimum, cases = ctx.history_days, policy.min_history_days, plan.wanted_cases
    facts: dict[str, FactValue] = {
        "history_days": days,
        "min_history_days": minimum,
        "wanted_cases": cases,
    }
    name = ctx.sku.name
    return finding(
        R.LOW_HISTORY,
        FindingAction.HOLD_LINE,
        facts,
        f"Only {days} days of sales history (need {minimum}): rough estimate {cases} case(s), "
        "not ordered without your answer.",
        f"सिर्फ़ {days} दिन की बिक्री का रिकॉर्ड है ({minimum} दिन चाहिए): अंदाज़ा {cases} केस, "
        "आपके जवाब के बिना ऑर्डर नहीं।",
        question_en=f"How many cases of {name} should we order? Rough estimate: {cases}.",
        question_hi=f"{name} के कितने केस मंगाएँ? अंदाज़ा: {cases}।",
    )


def estimated_history(plan: SkuPlan) -> RuleFinding | None:
    """R7: demand came from per-shop purchase summaries, not dated orders."""
    if plan.forecast.source is not DemandSource.CUSTOMER_HISTORY:
        return None
    return finding(
        R.ESTIMATED_HISTORY,
        FindingAction.NOTE,
        {},
        "Demand estimated from shop purchase summaries, not dated orders.",
        "माँग दुकानों की खरीद के सार से अनुमानित है, तारीख़ वाले ऑर्डर से नहीं।",
    )


def case_pack_mismatch(sku: Sku, terms: SupplierTerms) -> RuleFinding | None:
    """R7: the supplier's case size differs from the catalogue's. Use the supplier's; ask."""
    if terms.case_pack == sku.pieces_per_case:
        return None
    supplier, catalogue = terms.case_pack, sku.pieces_per_case
    facts: dict[str, FactValue] = {
        "supplier_case_pack": supplier,
        "catalogue_case_pack": catalogue,
    }
    return finding(
        R.CASE_PACK_MISMATCH,
        FindingAction.NOTE,
        facts,
        f"Supplier case is {supplier} pcs but the catalogue says {catalogue}; this PO uses the "
        f"supplier's {supplier}.",
        f"सप्लायर का केस {supplier} पीस का है, कैटलॉग में {catalogue} लिखा है; यह PO सप्लायर के "
        f"{supplier} से बना है।",
        question_en=f"Is a {sku.name} case {supplier} or {catalogue} pieces?",
        question_hi=f"{sku.name} का एक केस {supplier} पीस का है या {catalogue} का?",
    )


def missing_terms_for_shortfall(sku_id: str, short_pieces: int, order_id: str) -> RuleFinding:
    """R7: the trigger order was short on a SKU this supplier's terms do not cover."""
    return finding(
        R.MISSING_DATA,
        FindingAction.HOLD_LINE,
        {"sku_id": sku_id, "short_pieces": short_pieces, "order_id": order_id},
        f"{sku_id} was short by {short_pieces} pcs on order {order_id}, but this supplier has "
        "no terms for it.",
        f"ऑर्डर {order_id} में {sku_id} के {short_pieces} पीस कम पड़े, पर इस सप्लायर की शर्तों में यह नहीं है।",
        question_en=f"Which supplier should we order {sku_id} from?",
        question_hi=f"{sku_id} किस सप्लायर से मंगाएँ?",
    )


def missing_terms_for_ask(ask: CompanyAsk) -> RuleFinding:
    """R7: someone asked for a SKU this supplier's terms do not list."""
    return finding(
        R.MISSING_DATA,
        FindingAction.HOLD_LINE,
        {"sku_id": ask.sku_id, "asked_cases": ask.cases, "source": ask.source},
        f"{ask.source} asked for {ask.cases} cases of {ask.sku_id}, which this supplier's "
        "terms do not list.",
        f"{ask.source} ने {ask.sku_id} के {ask.cases} केस कहे, पर इस सप्लायर की शर्तों में यह नहीं है।",
        question_en=f"Should {ask.sku_id} be added to this supplier's terms?",
        question_hi=f"क्या {ask.sku_id} को इस सप्लायर की शर्तों में जोड़ें?",
    )


def not_in_catalogue(sku_id: str) -> RuleFinding:
    """R7: supplier terms name a SKU the catalogue does not have."""
    return finding(
        R.MISSING_DATA,
        FindingAction.HOLD_LINE,
        {"sku_id": sku_id},
        f"{sku_id} has supplier terms but is not in the catalogue.",
        f"{sku_id} सप्लायर की शर्तों में है, पर कैटलॉग में नहीं।",
        question_en=f"Is {sku_id} a valid SKU for our catalogue?",
        question_hi=f"क्या {sku_id} हमारे कैटलॉग का सही SKU है?",
    )


# --------------------------------------------------------------------------- R8


def is_new_trial(ctx: SkuContext, policy: ReplenishmentPolicy) -> bool:
    """R8: a company-flagged new SKU without enough history gets a cold-start trial."""
    return ctx.terms.new_launch and ctx.history_days < policy.min_history_days


def discontinued(plan: SkuPlan) -> RuleFinding | None:
    """R8: never order a discontinued SKU; hold whatever was needed or asked for."""
    ctx = plan.ctx
    if ctx.sku.active and not ctx.terms.discontinued:
        return None
    if plan.wanted_cases == 0 and ctx.ask is None and ctx.backorder_pieces == 0:
        return None
    cases = plan.wanted_cases
    return finding(
        R.DISCONTINUED,
        FindingAction.HOLD_LINE,
        {"wanted_cases": cases},
        f"Discontinued: not ordered ({cases} case(s) would otherwise be needed).",
        f"यह प्रोडक्ट बंद है: ऑर्डर नहीं (वरना {cases} केस चाहिए थे)।",
    )


def new_sku_trial(ctx: SkuContext, cases: int, policy: ReplenishmentPolicy) -> RuleFinding:
    """R8: explain a cold-start trial quantity for a new SKU."""
    days, review = ctx.history_days, policy.trial_review_days
    return finding(
        R.NEW_SKU_TRIAL,
        FindingAction.NOTE,
        {"history_days": days, "trial_cases": cases, "trial_review_days": review},
        f"New SKU with {days} days of history: trial order of {cases} case(s), LOW confidence; "
        f"review after {review} days.",
        f"नया प्रोडक्ट ({days} दिन का रिकॉर्ड): ट्रायल के लिए {cases} केस; {review} दिन बाद फिर देखें।",
    )
