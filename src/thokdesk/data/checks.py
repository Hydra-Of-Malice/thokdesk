"""Sanity checks over a ``World``. Each returns a list of human-readable problems (empty = OK).

``make_world.py`` refuses to write a world that fails any check, and the tests assert all of them.
"""

from __future__ import annotations

import re
from collections import defaultdict

from thokdesk.data.customers import FAKE_WA_PREFIX
from thokdesk.domain import Catalogue, UnitKind, World
from thokdesk.parsing.text import normalize

FAKE_WA_RE = re.compile(rf"^{FAKE_WA_PREFIX}\d{{4}}$")

# Single words that name a whole category, not a product. An alias must never be just one.
GENERIC_TERMS = frozenset(
    {
        "atta",
        "biscuit",
        "chai",
        "chini",
        "chips",
        "chocolate",
        "dal",
        "detergent",
        "maggi",
        "colgate",
        "namak",
        "namkeen",
        "noodles",
        "oil",
        "paste",
        "powder",
        "sabun",
        "salt",
        "shampoo",
        "soap",
        "sugar",
        "surf",
        "tea",
        "tel",
        "agarbatti",
        "cold drink",
        "juice",
        "बिस्कुट",
        "साबुन",
        "तेल",
        "चाय",
        "नमक",
        "चीनी",
        "आटा",
        "सर्फ",
        "मैगी",
    }
)


def alias_conflicts(catalogue: Catalogue) -> list[str]:
    """Aliases that are not unique enough to point at exactly one SKU.

    Flags an alias that (a) appears on two SKUs after normalisation, (b) equals another SKU's
    name, (c) is a bare category word, or (d) is shorter than three characters.
    """
    problems: list[str] = []
    owners: dict[str, set[str]] = defaultdict(set)
    names = {normalize(s.name): s.sku_id for s in catalogue.skus}
    for sku in catalogue.skus:
        for alias in sku.aliases:
            key = normalize(alias)
            owners[key].add(sku.sku_id)
            if key in names and names[key] != sku.sku_id:
                problems.append(f"{sku.sku_id}: alias {alias!r} is the name of {names[key]}")
            if key in GENERIC_TERMS:
                problems.append(f"{sku.sku_id}: alias {alias!r} is a bare category word")
            if len(key) < 3:
                problems.append(f"{sku.sku_id}: alias {alias!r} is too short")
    for key, skus in sorted(owners.items()):
        if len(skus) > 1:
            problems.append(f"alias {key!r} is shared by {sorted(skus)}")
    return problems


def catalogue_problems(catalogue: Catalogue) -> list[str]:
    """Structural problems: duplicate ids, pack sizes that do not divide the case, no aliases."""
    problems: list[str] = []
    ids = [s.sku_id for s in catalogue.skus]
    if len(ids) != len(set(ids)):
        problems.append("duplicate sku_id")
    for sku in catalogue.skus:
        for unit in (sku.pieces_per_inner, sku.pieces_per_strip):
            if unit and sku.pieces_per_case % unit:
                problems.append(f"{sku.sku_id}: inner/strip {unit} does not divide the case")
        if len(sku.aliases) < 2:
            problems.append(f"{sku.sku_id}: fewer than two aliases")
        if sku.sku_id.count("-") < 2:
            problems.append(f"{sku.sku_id}: id does not follow CAT-FAMILY-SIZE")
    return problems


def price_problems(world: World) -> list[str]:
    """Prices above the MRP cap, missing entries, or sell prices whose agent band hits the floor."""
    problems: list[str] = []
    book, skus = world.price_book, world.catalogue.by_id()
    agent_bp = book.policy.agent_band_bp
    floors = {
        (c.sku_id, c.unit): c.landed_cost_paise * (10_000 + c.min_margin_bp) / 10_000
        for c in book.costs
    }
    prices: list[tuple[str, UnitKind, int, str]] = []
    for price_list in book.price_lists:
        units = {(e.sku_id, e.unit) for e in price_list.entries}
        for sku_id in skus:
            if {(sku_id, UnitKind.CASE), (sku_id, UnitKind.PIECE)} - units:
                problems.append(f"{price_list.price_list_id}: {sku_id} lacks a case or piece price")
        prices += [
            (e.sku_id, e.unit, e.price_paise, price_list.price_list_id) for e in price_list.entries
        ]
        prices += [
            (s.sku_id, s.unit, s.price_paise, f"{price_list.price_list_id} slab")
            for s in price_list.slabs
        ]
    prices += [
        (o.sku_id, o.unit, o.price_paise, f"override {o.customer_id}") for o in book.overrides
    ]
    for sku_id, unit, price, where in prices:
        cap = skus[sku_id].mrp_paise * (skus[sku_id].pieces_per(unit) or 0)
        if price > cap:
            problems.append(f"{where}: {sku_id} {unit} price {price} above MRP cap {cap}")
        floor = floors.get((sku_id, unit))
        if floor is None:
            problems.append(f"{sku_id} {unit}: no cost row")
        elif price * (10_000 - agent_bp) / 10_000 <= floor:
            problems.append(f"{where}: {sku_id} {unit} agent band reaches the floor")
    return problems


def reference_problems(world: World) -> list[str]:
    """Dangling references between customers, SKUs, stock, invoices and histories."""
    problems: list[str] = []
    skus = world.catalogue.by_id()
    customer_ids = {c.customer_id for c in world.customers}
    list_ids = {p.price_list_id for p in world.price_book.price_lists}
    for customer in world.customers:
        if not FAKE_WA_RE.match(customer.wa_id):
            problems.append(f"{customer.customer_id}: wa_id {customer.wa_id} not in fake range")
        if customer.price_list_id not in list_ids:
            problems.append(f"{customer.customer_id}: unknown price list")
        problems += [
            f"{customer.customer_id}: code {c} -> unknown {s}"
            for c, s in customer.buyer_item_codes.items()
            if s not in skus
        ]
    if len({c.wa_id for c in world.customers}) != len(world.customers):
        problems.append("duplicate wa_id")
    if {s.sku_id for s in world.stock} != set(skus):
        problems.append("stock does not cover exactly the catalogue")
    for invoice in world.invoices:
        if invoice.customer_id not in customer_ids or invoice.due_on < invoice.issued_on:
            problems.append(f"{invoice.invoice_id}: bad customer or dates")
    for history in world.histories:
        missing = [s for s in [*history.items, *history.learned_aliases.values()] if s not in skus]
        problems += [f"{history.customer_id}: unknown sku {s}" for s in missing]
    return problems


def world_problems(world: World) -> list[str]:
    """Every check above, concatenated."""
    return [
        *catalogue_problems(world.catalogue),
        *alias_conflicts(world.catalogue),
        *price_problems(world),
        *reference_problems(world),
    ]
