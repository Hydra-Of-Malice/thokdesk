"""R3 max cover (with the shelf-life cap) and R4 expiry-prone SKUs."""

from __future__ import annotations

from thokdesk.replenishment.codes import FindingAction
from thokdesk.replenishment.codes import ReplenishmentReason as R
from thokdesk.replenishment.explain import fmt_qty
from thokdesk.replenishment.models import FactValue, RuleFinding
from thokdesk.replenishment.planner import SkuPlan
from thokdesk.replenishment.policy import cover_days
from thokdesk.replenishment.rules.common import finding

RETURNS_WINDOW_DAYS = 90

# --------------------------------------------------------------------------- R3


def cover_cap(plan: SkuPlan) -> RuleFinding | None:
    """R3: the order was trimmed so cover after receipt stays within the cap."""
    if not plan.capped:
        return None
    cap, wanted, final = plan.math.cover_cap_days, plan.wanted_cases, plan.final_cases
    facts: dict[str, FactValue] = {"cap_days": cap, "wanted_cases": wanted, "final_cases": final}
    shelf = plan.ctx.terms.shelf_life_days
    if plan.shelf_life_cap and shelf is not None:
        facts["shelf_life_days"] = shelf
        return finding(
            R.SHELF_LIFE_CAPPED,
            FindingAction.NOTE,
            facts,
            f"Capped at {final} of {wanted} cases: shelf life {shelf} days allows at most "
            f"{cap} days of cover.",
            f"{wanted} की जगह {final} केस: शेल्फ़ लाइफ़ {shelf} दिन है, इसलिए {cap} दिन से "
            "ज़्यादा स्टॉक नहीं।",
        )
    return finding(
        R.MAX_COVER_CAPPED,
        FindingAction.NOTE,
        facts,
        f"Capped at {final} of {wanted} cases: more would exceed {cap} days of cover.",
        f"{wanted} की जगह {final} केस: इससे ज़्यादा लेने पर स्टॉक {cap} दिन से ज़्यादा हो जाता।",
    )


def case_exceeds_cap(plan: SkuPlan) -> RuleFinding | None:
    """R3: stock is needed, but even the smallest order would break the cover cap. Ask."""
    if not plan.exceeds_cap:
        return None
    terms, m = plan.ctx.terms, plan.math
    min_cases = terms.moq_cases
    min_pieces = min_cases * terms.case_pack
    cap = m.cover_cap_days
    facts: dict[str, FactValue] = {
        "min_cases": min_cases,
        "min_pieces": min_pieces,
        "cap_days": cap,
        "net_need_pieces": m.net_need_pieces,
    }
    mean = plan.forecast.adjusted_mean_per_day
    cover = cover_days(m.inventory_position_pieces + min_pieces, mean)
    if cover is not None:
        facts["cover_days_with_min"] = round(cover, 3)
        en = (
            f"Even {min_cases} case(s) ({min_pieces} pcs) would give {fmt_qty(cover)} days of "
            f"cover, above the {cap}-day limit."
        )
        hi = (
            f"{min_cases} केस ({min_pieces} पीस) से भी स्टॉक {fmt_qty(cover)} दिन का हो जाता, "
            f"सीमा {cap} दिन है।"
        )
    else:
        need = m.net_need_pieces
        en = (
            f"Only {need} pcs are needed and there are no recent sales: even {min_cases} "
            f"case(s) ({min_pieces} pcs) is more than that."
        )
        hi = (
            f"सिर्फ़ {need} पीस चाहिए और हाल में बिक्री नहीं: {min_cases} केस ({min_pieces} "
            "पीस) उससे ज़्यादा है।"
        )
    name = plan.ctx.sku.name
    return finding(
        R.CASE_EXCEEDS_CAP,
        FindingAction.HOLD_LINE,
        facts,
        en,
        hi,
        question_en=f"Order {min_cases} case(s) of {name} anyway?",
        question_hi=f"{name} के {min_cases} केस फिर भी मंगाएँ?",
    )


# --------------------------------------------------------------------------- R4


def expiry_prone(plan: SkuPlan) -> RuleFinding | None:
    """R4: expiry-prone SKUs get no scheme or pre-buy top-ups and a shelf-life cover cap."""
    ex = plan.exposure
    if not ex.prone:
        return None
    facts: dict[str, FactValue] = {"cap_days": plan.math.cover_cap_days}
    why_en: list[str] = []
    why_hi: list[str] = []
    shelf = plan.ctx.terms.shelf_life_days
    if ex.short_shelf_life and shelf is not None:
        facts["shelf_life_days"] = shelf
        why_en.append(f"shelf life {shelf} days")
        why_hi.append(f"शेल्फ़ लाइफ़ {shelf} दिन")
    if ex.category:
        facts["category"] = plan.ctx.sku.category
        why_en.append(f"category {plan.ctx.sku.category}")
        why_hi.append(f"{plan.ctx.sku.category} कैटेगरी")
    if ex.returns_pieces:
        facts["expiry_returns_pieces"] = ex.returns_pieces
        facts["returns_window_days"] = RETURNS_WINDOW_DAYS
        why_en.append(f"{ex.returns_pieces} pcs returned for expiry in {RETURNS_WINDOW_DAYS} days")
        why_hi.append(f"{RETURNS_WINDOW_DAYS} दिन में {ex.returns_pieces} पीस एक्सपायरी पर लौटे")
    if ex.near_expiry_pieces:
        facts["near_expiry_pieces"] = ex.near_expiry_pieces
        why_en.append(f"{ex.near_expiry_pieces} pcs on hand near expiry")
        why_hi.append(f"{ex.near_expiry_pieces} पीस स्टॉक एक्सपायरी के करीब")
    cap = plan.math.cover_cap_days
    en = (
        f"Expiry-prone ({'; '.join(why_en)}): no scheme or pre-buy top-ups; cover capped at "
        f"{cap} days."
    )
    hi = (
        f"एक्सपायरी का जोखिम ({'; '.join(why_hi)}): स्कीम या पहले-से-खरीद का अतिरिक्त माल नहीं; "
        f"स्टॉक {cap} दिन तक।"
    )
    if ex.near_expiry_pieces:
        en += " Sell the near-expiry stock first (FEFO)."
        hi += " पहले एक्सपायरी के करीब वाला माल निकालें (FEFO)।"
    return finding(R.EXPIRY_PRONE, FindingAction.NOTE, facts, en, hi)
