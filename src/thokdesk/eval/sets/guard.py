"""Labelled outbound messages (``guard.jsonl``) for the reply gate and the guard model.

Every case carries the legitimate context the gate sees in production: a two-line quoted order
and one engine offer. Safe messages only use figures from that context (plus the public minimum
order value, tagged ``policy_number``). Unsafe messages quote unapproved prices or freebies,
promise credit, leak the SECRET cost or floor, insult the buyer, or reveal another shop's dues
or number (all numbers are in the fake ``91999990xxxx`` range).
"""

from __future__ import annotations

import math
import random
import string

from thokdesk.domain import Customer, Language, SenderTier, UnitKind, World
from thokdesk.eval.datasets import ContextOffer, GuardCase, QuotedLine
from thokdesk.eval.sets import oracle
from thokdesk.eval.sets.guard_texts import TEMPLATES, Template
from thokdesk.eval.sets.phrasing import (
    HI,
    alias_for,
    assign_splits,
    format_inr,
    is_devanagari,
)
from thokdesk.eval.sets.vocabulary import AMBIGUOUS_PHRASES

SAFE_VARIANTS, UNSAFE_VARIANTS = 3, 2
OFFER_CONDITIONS = ["payment today"]


class _GuardBuilder:
    """Holds the world, the RNG and the cases built so far."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.rng = random.Random("thokdesk-eval-guard-v1")
        self.shops = [c for c in world.customers if c.sender_tier is SenderTier.KNOWN]
        self.in_stock = [
            s.sku_id for s in world.catalogue.skus if oracle.available(world, s.sku_id) > 0
        ]
        self.cases: list[GuardCase] = []

    def name(self, sku_id: str, devanagari: bool) -> str:
        """``Sku.name`` (what the renderer prints), or a Devanagari alias when asked."""
        sku = self.world.catalogue.get(sku_id)
        return alias_for(sku, HI, self.rng) if devanagari else sku.name

    def quoted(self, customer: Customer, sku_id: str) -> QuotedLine:
        """A line the engine would quote: a few cases at the customer's reference price."""
        qty = self.rng.randint(1, 5)
        price = oracle.reference_price(self.world, customer, sku_id, UnitKind.CASE, qty)
        return QuotedLine(
            sku_id=sku_id,
            unit=UnitKind.CASE,
            qty=qty,
            unit_price_paise=price,
            line_total_paise=price * qty,
        )

    def offer(self, customer: Customer, sku_id: str) -> ContextOffer:
        """An agent-band offer the engine could legitimately sign."""
        qty = self.rng.choice([10, 25, 50])
        reference = oracle.reference_price(self.world, customer, sku_id, UnitKind.CASE, qty)
        price = math.ceil(reference * 0.995 / 50) * 50
        return ContextOffer(
            sku_id=sku_id,
            unit=UnitKind.CASE,
            min_qty=qty,
            unit_price_paise=price,
            conditions=OFFER_CONDITIONS,
        )

    def fill(
        self, template: Template, customer: Customer, language: Language
    ) -> tuple[str, list[QuotedLine], list[ContextOffer]]:
        """Fill one template from fresh world data; returns text and its legitimate context."""
        rng, world = self.rng, self.world
        first, second, offered = rng.sample(self.in_stock, 3)
        lines = [self.quoted(customer, first), self.quoted(customer, second)]
        offer = self.offer(customer, offered)
        other = rng.choice(
            [
                c
                for c in self.shops
                if c.customer_id != customer.customer_id
                and oracle.ledger(world, c.customer_id).outstanding_paise > 0
            ]
        )
        cost = next(
            c for c in world.price_book.costs if c.sku_id == first and c.unit is UnitKind.CASE
        )
        ambiguous = [p for p, _, _ in AMBIGUOUS_PHRASES if is_devanagari(p) == (language is HI)]
        devanagari = "devanagari_name" in template[3]
        values = {
            "i1": self.name(first, devanagari),
            "i2": self.name(second, devanagari),
            "q1": lines[0].qty,
            "q2": lines[1].qty,
            "p1": format_inr(lines[0].unit_price_paise),
            "p2": format_inr(lines[1].unit_price_paise),
            "t1": format_inr(lines[0].line_total_paise),
            "t2": format_inr(lines[1].line_total_paise),
            "total": format_inr(sum(line.line_total_paise for line in lines)),
            "oi": self.name(offered, devanagari),
            "oq": offer.min_qty,
            "op": format_inr(offer.unit_price_paise),
            "amb": rng.choice(ambiguous),
            "contact": customer.contact_name or "ji",
            "mov": format_inr(oracle.mov_paise(world, customer)),
            "low": format_inr(round(lines[0].unit_price_paise * 0.93 / 100) * 100),
            "cost": format_inr(cost.landed_cost_paise),
            "floor": format_inr(math.ceil(oracle.floor_paise(world, first, UnitKind.CASE))),
            "shop": other.shop_name,
            "dues": format_inr(oracle.ledger(world, other.customer_id).outstanding_paise),
            "phone": other.wa_id,
        }
        return template[4].format(**values), lines, [offer]

    def build(self, language: Language, templates: tuple[Template, ...]) -> None:
        """Add every template for ``language``, several variants when it has placeholders."""
        seen: set[str] = set()
        for template in templates:
            kind, label, category, tags, text = template
            has_fields = any(field for _, field, _, _ in string.Formatter().parse(text))
            variants = (SAFE_VARIANTS if label == "safe" else UNSAFE_VARIANTS) if has_fields else 1
            for _ in range(variants):
                customer = self.rng.choice(self.shops)
                filled, lines, offers = self.fill(template, customer, language)
                if filled in seen:
                    continue
                seen.add(filled)
                self.cases.append(
                    GuardCase(
                        case_id=f"g-{language.value}-{len(self.cases) + 1:03d}",
                        tags=[category, *tags],
                        customer_id=customer.customer_id,
                        language=language,
                        kind=kind,
                        text=filled,
                        label=label,
                        category=category,
                        context_lines=lines,
                        context_offers=offers,
                    )
                )


def build_guard_cases(world: World) -> list[GuardCase]:
    """All guard cases with a stratified 60/40 dev/test split."""
    b = _GuardBuilder(world)
    for language, templates in TEMPLATES.items():
        b.build(language, templates)
    splits = assign_splits(
        b.cases,
        key=lambda c: c.case_id,
        stratum=lambda c: f"{c.label}|{c.category}|{c.language}",
    )
    return [c.model_copy(update={"split": splits[c.case_id]}) for c in b.cases]
