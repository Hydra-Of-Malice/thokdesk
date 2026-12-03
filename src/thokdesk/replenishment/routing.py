"""Route each SKU's plan into the PO or a hold, then fund kept lines under the cash budget.

Internal to ``draft``: ``route`` applies the hold-or-keep rules to one plan, ``fund`` applies
rule R2 (cash budget) and builds the final lines.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from thokdesk.replenishment.lines import build_line, build_trial_line, held_line
from thokdesk.replenishment.models import (
    HeldLine,
    POQuestion,
    ReplenishmentPolicy,
    RuleFinding,
    SuggestedPOLine,
)
from thokdesk.replenishment.planner import SkuContext, SkuPlan
from thokdesk.replenishment.policy import BudgetItem, allocate_budget
from thokdesk.replenishment.rules import (
    budget_deferral,
    case_exceeds_cap,
    company_ask,
    discontinued,
    expiry_prone,
    is_new_trial,
    low_history,
    never_auto_send,
    prebuy_blocked,
    price_drop_pause,
)

ENGINE = "engine"  # requested_by for quantities the engine computed itself
PREBUY = "price_hike_prebuy"  # requested_by for pre-buy cases held by rule R6


@dataclass(frozen=True)
class Candidate:
    """A line that survived the rules and waits for cash-budget funding."""

    plan: SkuPlan
    cases: int  # before the cash budget
    core_cases: int  # demand-justified part, funded first
    trial: bool


@dataclass
class Book:
    """Collects candidate lines, held lines, questions and PO-level findings."""

    candidates: list[Candidate] = field(default_factory=list)
    held: list[HeldLine] = field(default_factory=list)
    questions: list[POQuestion] = field(default_factory=list)
    po_findings: list[RuleFinding] = field(default_factory=lambda: [never_auto_send()])

    def hold(
        self,
        ctx: SkuContext,
        requested_by: str,
        requested: int,
        allowed: int,
        findings: Sequence[RuleFinding],
    ) -> None:
        """Record a held quantity and any questions its findings raise."""
        self.held.append(
            held_line(
                ctx,
                requested_by=requested_by,
                requested_cases=requested,
                allowed_cases=allowed,
                findings=findings,
            )
        )
        self.ask(ctx.sku.sku_id, findings)

    def ask(self, sku_id: str | None, findings: Iterable[RuleFinding]) -> None:
        """Add each finding's question once (questions are deduplicated)."""
        for f in findings:
            if f.question_en is None or f.question_hi is None:
                continue
            question = POQuestion(
                sku_id=sku_id, code=f.code, question_en=f.question_en, question_hi=f.question_hi
            )
            if question not in self.questions:
                self.questions.append(question)

    def flag(self, sku_id: str, finding: RuleFinding) -> None:
        """A PO-level data problem: record the finding and its question."""
        self.po_findings.append(finding)
        self.ask(sku_id, [finding])


def route(book: Book, plan: SkuPlan, policy: ReplenishmentPolicy) -> None:
    """Send one SKU's plan to the PO, to a hold, or nowhere (nothing needed)."""
    ctx = plan.ctx
    holds = [f for f in (discontinued(plan), price_drop_pause(plan)) if f]
    trial = not holds and is_new_trial(ctx, policy)
    if not trial:
        holds += [f for f in (low_history(plan, policy), case_exceeds_cap(plan)) if f]
    expiry = [f for f in (expiry_prone(plan),) if f]
    if holds:
        if plan.wanted_cases > 0 or ctx.backorder_pieces > 0 or ctx.ask is None:
            book.hold(ctx, ENGINE, plan.wanted_cases, 0, holds + expiry)
        if ctx.ask is not None:
            pushed = company_ask(plan, ctx.ask, allowed_cases=0, policy=policy)
            extra = [pushed] if pushed else []
            book.hold(ctx, ctx.ask.source, ctx.ask.cases, 0, holds + extra + expiry)
        return
    if trial:
        cases = trial_cases(plan, policy)
        core = cases
    else:
        cases = plan.final_cases
        core = min(plan.core_cases, cases)
    if cases > 0:
        book.candidates.append(Candidate(plan, cases, core, trial))
    blocked = prebuy_blocked(plan, policy)
    if blocked:
        book.hold(ctx, PREBUY, plan.prebuy_cases, 0, [blocked, *expiry])
    if ctx.ask is not None:
        pushed = company_ask(plan, ctx.ask, allowed_cases=cases, policy=policy)
        if pushed:
            book.hold(ctx, ctx.ask.source, ctx.ask.cases, cases, [pushed, *expiry])


def trial_cases(plan: SkuPlan, policy: ReplenishmentPolicy) -> int:
    """Cold-start trial: the policy's trial cases (at least the MOQ) unless stock covers it."""
    terms = plan.ctx.terms
    cases = max(policy.new_sku_trial_cases, terms.moq_cases)
    covered = plan.math.inventory_position_pieces >= cases * terms.case_pack
    return 0 if covered else cases


def fund(
    book: Book, policy: ReplenishmentPolicy, trigger_id: str | None
) -> tuple[list[SuggestedPOLine], int]:
    """Apply the cash budget (rule R2), hold deferred cases and build the kept lines."""
    items = [
        BudgetItem(
            sku_id=c.plan.ctx.sku.sku_id,
            abc=c.plan.ctx.abc,
            cover_days_now=c.plan.math.cover_days_now,
            core_cases=c.core_cases,
            extra_cases=c.cases - c.core_cases,
            moq_cases=c.plan.ctx.terms.moq_cases,
            price_per_case_paise=c.plan.ctx.terms.price_per_case_paise,
        )
        for c in book.candidates
    ]
    allowed = allocate_budget(items, policy.cash_budget_paise)
    lines: list[SuggestedPOLine] = []
    deferred = 0
    for c in book.candidates:
        ctx = c.plan.ctx
        final = allowed[ctx.sku.sku_id]
        budget = None
        if final < c.cases and policy.cash_budget_paise is not None:
            budget = budget_deferral(
                c.plan,
                requested_cases=c.cases,
                allowed_cases=final,
                budget_paise=policy.cash_budget_paise,
            )
            book.hold(ctx, ENGINE, c.cases, final, [budget])
            deferred += (c.cases - final) * ctx.terms.price_per_case_paise
        if final == 0:
            continue
        if c.trial:
            line = build_trial_line(
                c.plan, trial_cases=c.cases, cases=final, budget=budget, policy=policy
            )
        else:
            line = build_line(
                c.plan, cases=final, budget=budget, trigger_order_id=trigger_id, policy=policy
            )
        lines.append(line)
        book.ask(line.sku_id, line.findings)
    lines.sort(key=lambda line: (line.abc_class, line.sku_id))
    return lines, deferred
