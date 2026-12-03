"""R9 inbound invoice mismatch: compare a supplier invoice with the approved PO."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from thokdesk.replenishment.codes import FindingAction, POStatus
from thokdesk.replenishment.codes import ReplenishmentReason as R
from thokdesk.replenishment.explain import fmt_inr, fmt_qty
from thokdesk.replenishment.models import (
    DraftPurchaseOrder,
    FactValue,
    InvoiceLine,
    RuleFinding,
    SupplierTerms,
)
from thokdesk.replenishment.rules.common import finding

DEFAULT_MIN_SHELF_LIFE_FRACTION = 0.6


def _invoice_hold(code: R, facts: dict[str, FactValue], en: str, hi: str, name: str) -> RuleFinding:
    return finding(
        code,
        FindingAction.HOLD_LINE,
        facts,
        en,
        hi,
        question_en=f"Hold stock acceptance for {name} and draft a claim?",
        question_hi=f"{name} का माल रोककर क्लेम का ड्राफ़्ट बनाएँ?",
    )


def check_inbound_invoice(
    po: DraftPurchaseOrder,
    invoice_lines: Sequence[InvoiceLine],
    terms: Mapping[str, SupplierTerms],
    *,
    min_shelf_life_fraction: float = DEFAULT_MIN_SHELF_LIFE_FRACTION,
) -> list[RuleFinding]:
    """R9 hook: compare a supplier invoice with the PO; every mismatch holds stock acceptance.

    Flags an unapproved PO, lines not on the PO, short or over supply, a rate above the PO rate
    and batches with less than ``min_shelf_life_fraction`` of shelf life left.
    """
    findings: list[RuleFinding] = []
    if po.status is not POStatus.APPROVED:
        findings.append(
            _invoice_hold(
                R.INVOICE_PO_NOT_APPROVED,
                {"po_draft_id": po.po_draft_id, "status": po.status.value},
                f"Invoice received against PO {po.po_draft_id}, which is {po.status.value}, "
                "not approved.",
                f"PO {po.po_draft_id} मंज़ूर नहीं है ({po.status.value}), फिर भी बिल आया है।",
                po.po_draft_id,
            )
        )
    ordered = {line.sku_id: line for line in po.lines}
    invoiced: dict[str, int] = {}
    for inv in invoice_lines:
        line = ordered.get(inv.sku_id) if inv.sku_id else None
        if line is None:
            findings.append(
                _invoice_hold(
                    R.INVOICE_NOT_ON_PO,
                    {"description": inv.description, "cases": inv.cases},
                    f"Invoice line '{inv.description}' ({inv.cases} cases) is not on the PO.",
                    f"बिल की लाइन '{inv.description}' ({inv.cases} केस) PO में नहीं है।",
                    inv.description,
                )
            )
            continue
        invoiced[line.sku_id] = invoiced.get(line.sku_id, 0) + inv.cases
        if inv.price_per_case_paise > line.price_per_case_paise:
            findings.append(
                _invoice_hold(
                    R.INVOICE_RATE_ABOVE_PO,
                    {
                        "invoice_rate_paise": inv.price_per_case_paise,
                        "po_rate_paise": line.price_per_case_paise,
                    },
                    f"{line.sku_name}: invoiced at {fmt_inr(inv.price_per_case_paise)}/case, "
                    f"above the PO rate {fmt_inr(line.price_per_case_paise)}.",
                    f"{line.sku_name}: बिल में {fmt_inr(inv.price_per_case_paise)}/केस, PO का "
                    f"रेट {fmt_inr(line.price_per_case_paise)} है।",
                    line.sku_name,
                )
            )
        findings.extend(_shelf_life_check(inv, line.sku_name, terms, min_shelf_life_fraction))
    for sku_id, line in ordered.items():
        got = invoiced.get(sku_id, 0)
        if got == line.cases:
            continue
        code = R.INVOICE_SHORT_SUPPLY if got < line.cases else R.INVOICE_OVER_SUPPLY
        word_en, word_hi = ("short", "कम") if got < line.cases else ("extra", "ज़्यादा")
        gap = abs(line.cases - got)
        findings.append(
            _invoice_hold(
                code,
                {"po_cases": line.cases, "invoiced_cases": got, "gap_cases": gap},
                f"{line.sku_name}: PO {line.cases} cases, invoiced {got} ({gap} {word_en}).",
                f"{line.sku_name}: PO में {line.cases} केस, बिल में {got} ({gap} {word_hi})।",
                line.sku_name,
            )
        )
    return findings


def _shelf_life_check(
    inv: InvoiceLine, name: str, terms: Mapping[str, SupplierTerms], min_fraction: float
) -> list[RuleFinding]:
    item_terms = terms.get(inv.sku_id) if inv.sku_id else None
    shelf = item_terms.shelf_life_days if item_terms else None
    if shelf is None or inv.shelf_life_left_days is None:
        return []
    left_pct = round(100 * inv.shelf_life_left_days / shelf, 1)
    min_pct = round(100 * min_fraction, 1)
    if left_pct >= min_pct:
        return []
    batch = inv.batch or "unknown"
    facts: dict[str, FactValue] = {
        "batch": batch,
        "shelf_life_left_days": inv.shelf_life_left_days,
        "shelf_life_days": shelf,
        "shelf_life_left_pct": left_pct,
        "min_shelf_life_pct": min_pct,
    }
    return [
        _invoice_hold(
            R.INVOICE_SHORT_SHELF_LIFE,
            facts,
            f"{name} batch {batch}: {inv.shelf_life_left_days} of {shelf} days shelf life left "
            f"({fmt_qty(left_pct)}%), below {fmt_qty(min_pct)}%.",
            f"{name} बैच {batch}: {shelf} में से {inv.shelf_life_left_days} दिन की शेल्फ़ लाइफ़ "
            f"बची ({fmt_qty(left_pct)}%), {fmt_qty(min_pct)}% से कम।",
            name,
        )
    ]
