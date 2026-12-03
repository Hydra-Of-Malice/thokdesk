"""Labelled product mentions for the matching benchmark (``matching.jsonl``).

Labelling policy (also in ``eval/datasets/README.md``):

* **matched**: exactly one SKU fits, using the catalogue plus this shop's buyer codes, learned
  slang and history. A family phrase ("parle g") counts as matched only when the shop's history
  holds exactly one member of that family.
* **ambiguous**: two or more SKUs fit equally well. ``acceptable_sku_ids`` lists them.
* **no_match**: nothing in the catalogue is that product.
* **unit_missing**: the SKU is clear, a quantity is given, but no unit, and the SKU sells in
  more than one unit.
"""

from __future__ import annotations

import random
import re
from decimal import Decimal

from thokdesk.domain import (
    Customer,
    CustomerTier,
    Language,
    MatchStatus,
    SenderTier,
    Sku,
    UnitKind,
    World,
)
from thokdesk.eval.datasets import MatchingCase
from thokdesk.eval.sets.phrasing import (
    EN,
    HI,
    HL,
    alias_for,
    assign_splits,
    english_name,
    is_devanagari,
    misspell,
    price_point_in,
    quantity_text,
)
from thokdesk.eval.sets.vocabulary import AMBIGUOUS_PHRASES, LEARNED_CROSS, OUT_OF_CATALOGUE

M = MatchStatus
_PACK_RE = re.compile(r"(\d) (G|KG|ML|L)\b")


def _language_of(text: str, default: Language = HL) -> Language:
    return HI if is_devanagari(text) else default


def _unit_and_qty(sku: Sku, rng: random.Random) -> tuple[UnitKind, Decimal]:
    options: list[tuple[UnitKind, float]] = [(UnitKind.CASE, 0.5), (UnitKind.PIECE, 0.1)]
    if sku.pieces_per_inner:
        options.append((UnitKind.INNER, 0.2))
    if sku.pieces_per_strip:
        options.append((UnitKind.STRIP, 0.2))
    if sku.pieces_per_case % 12 == 0 and sku.category in {"bath_soap", "toothpaste", "biscuits"}:
        options.append((UnitKind.DOZEN, 0.15))
    unit = rng.choices([u for u, _ in options], weights=[w for _, w in options])[0]
    qty = {
        UnitKind.CASE: lambda: Decimal(rng.randint(1, 5)),
        UnitKind.INNER: lambda: Decimal(rng.randint(1, 6)),
        UnitKind.STRIP: lambda: Decimal(rng.randint(2, 10)),
        UnitKind.DOZEN: lambda: rng.choice(
            [Decimal(1), Decimal("1.5"), Decimal(2), Decimal("2.5"), Decimal(3)]
        ),
        UnitKind.PIECE: lambda: Decimal(rng.randint(2, 24)),
    }[unit]()
    return unit, qty


def _join(product: str, qty: str, language: Language, rng: random.Random) -> str:
    templates = ["{p} {q}", "{q} {p}", "{p} - {q}"]
    if language is EN:
        templates.append("{p} x {q}")
    return rng.choice(templates).format(p=product, q=qty)


class _Builder:
    """Collects matching cases with stable, per-kind ids."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.rng = random.Random("thokdesk-eval-matching-v1")
        self.cases: list[MatchingCase] = []
        self.counters: dict[str, int] = {}
        self.shops = [c for c in world.customers if c.sender_tier is SenderTier.KNOWN]

    def add(
        self,
        kind: str,
        customer: Customer,
        product: str,
        *,
        status: MatchStatus,
        sku_id: str | None,
        unit: UnitKind | None = UnitKind.CASE,
        qty: Decimal | None = None,
        language: Language | None = None,
        acceptable: list[str] | None = None,
        code: str | None = None,
        tags: list[str] | None = None,
        text: str | None = None,
    ) -> None:
        """Append one case; renders the quantity phrase unless ``text`` is given."""
        language = language or _language_of(product)
        qty = Decimal(self.rng.randint(1, 5)) if qty is None else qty
        q_text = quantity_text(qty, unit, language, self.rng)
        self.counters[kind] = self.counters.get(kind, 0) + 1
        self.cases.append(
            MatchingCase(
                case_id=f"m-{kind}-{self.counters[kind]:03d}",
                tags=[kind, *(tags or [])],
                customer_id=customer.customer_id,
                language=language,
                text=text or _join(product, q_text, language, self.rng),
                product_text=product,
                quantity=qty,
                unit=unit,
                quantity_text=q_text,
                price_point_paise=price_point_in(product),
                buyer_item_code=code,
                expected_status=status,
                expected_sku_id=sku_id,
                acceptable_sku_ids=acceptable or [],
            )
        )

    def shop_for(self, product: str, members: set[str], wanted: int) -> Customer | None:
        """A shop whose history holds exactly ``wanted`` of ``members`` and no clashing slang."""
        shops = list(self.shops)
        self.rng.shuffle(shops)
        for shop in shops:
            history = self.world.history(shop.customer_id)
            if any(phrase in product.lower() for phrase in history.learned_aliases):
                continue
            if len(members & set(history.items)) == wanted:
                return shop
        return None

    def any_shop(self, product: str) -> Customer:
        """A random shop whose learned slang does not overlap ``product``."""
        shop = self.shop_for(product, set(), 0)
        assert shop is not None
        return shop


def _alias_cases(b: _Builder) -> None:
    for sku in b.world.catalogue.skus:
        language = b.rng.choices([HL, HI, EN], weights=[5, 3, 2])[0]
        product = alias_for(sku, language, b.rng)
        unit, qty = _unit_and_qty(sku, b.rng)
        b.add(
            "alias",
            b.any_shop(product),
            product,
            status=M.MATCHED,
            sku_id=sku.sku_id,
            unit=unit,
            qty=qty,
            language=_language_of(product, language),
        )
        roll = b.rng.random()
        if roll < 0.2:
            latin = [a for a in sku.aliases if not is_devanagari(a)]
            product = misspell(b.rng.choice(latin), b.rng)
            unit, qty = _unit_and_qty(sku, b.rng)
            b.add(
                "misspelt",
                b.any_shop(product),
                product,
                status=M.MATCHED,
                sku_id=sku.sku_id,
                unit=unit,
                qty=qty,
                language=HL,
                tags=["misspelling"],
            )
        elif roll < 0.35:
            product = english_name(sku)
            unit, qty = _unit_and_qty(sku, b.rng)
            b.add(
                "name",
                b.any_shop(product),
                product,
                status=M.MATCHED,
                sku_id=sku.sku_id,
                unit=unit,
                qty=qty,
                language=EN,
            )


def _ambiguous_cases(b: _Builder) -> None:
    for phrase, ids, resolvable in AMBIGUOUS_PHRASES:
        members = set(ids)
        shop = b.shop_for(phrase, members, 0)
        if shop:
            b.add(
                "ambiguous",
                shop,
                phrase,
                status=M.AMBIGUOUS,
                sku_id=None,
                acceptable=sorted(members),
            )
        if resolvable:
            shop = b.shop_for(phrase, members, 1)
            if shop:
                (sku_id,) = members & set(b.world.history(shop.customer_id).items)
                b.add(
                    "history",
                    shop,
                    phrase,
                    status=M.MATCHED,
                    sku_id=sku_id,
                    tags=["history_dependent"],
                )
    shop = b.shop_for("maggi", {s.sku_id for s in b.world.catalogue.skus if s.brand == "Maggi"}, 0)
    assert shop is not None
    b.add(
        "ambiguous",
        shop,
        "maggi 12 wala",
        status=M.AMBIGUOUS,
        sku_id=None,
        unit=UnitKind.INNER,
        qty=Decimal(3),
        text="Maggi 12 wala box 3",
        tags=["edge:2", "price_or_pack_count"],
        acceptable=["NDL-MAGGI-MASALA-70", "NDL-MAGGI-MASALA-840"],
    )


def _learned_alias_cases(b: _Builder) -> None:
    for history in b.world.histories:
        owner = b.world.customer(history.customer_id)
        for phrase, sku_id in history.learned_aliases.items():
            b.add(
                "learned",
                owner,
                phrase,
                status=M.MATCHED,
                sku_id=sku_id,
                tags=["learned_alias", "history_dependent"],
            )
            members = set(LEARNED_CROSS[phrase])
            other = b.shop_for(phrase, members, 0)
            if other and other.customer_id != owner.customer_id:
                b.add(
                    "ambiguous",
                    other,
                    phrase,
                    status=M.AMBIGUOUS,
                    sku_id=None,
                    acceptable=sorted(members),
                    tags=["other_shops_slang"],
                )


def code_description(sku: Sku) -> str:
    """How a supermarket PO describes an item: upper case, pack glued, e.g. ``PARLE-G ... 65G``."""
    return _PACK_RE.sub(r"\1\2", english_name(sku).upper())


def po_line(code: str, description: str, qty: int, uom: str) -> str:
    """One pipe-separated purchase-order row: code, description, quantity, unit of measure."""
    return f"{code} | {description} | {qty} | {uom}"


def _buyer_code_cases(b: _Builder) -> None:
    by_id = b.world.catalogue.by_id()
    stores = [c for c in b.shops if c.tier is CustomerTier.MODERN_TRADE]
    for store in stores:
        codes = list(store.buyer_item_codes.items())
        for code, sku_id in b.rng.sample(codes, 9):
            uom = b.rng.choice(["CS", "CS", "EA"])
            unit = UnitKind.CASE if uom == "CS" else UnitKind.PIECE
            qty = b.rng.randint(1, 6) if uom == "CS" else b.rng.randint(6, 48)
            description = code_description(by_id[sku_id])
            b.add(
                "buyer_code",
                store,
                description,
                status=M.MATCHED,
                sku_id=sku_id,
                unit=unit,
                qty=Decimal(qty),
                language=EN,
                code=code,
                tags=["buyer_code"],
                text=po_line(code, description, qty, uom),
            )
    other = {c.customer_id: c for c in stores}
    fresh, daily = other["C027"], other["C028"]
    foreign_code = next(iter(daily.buyer_item_codes))
    # A code this store never used: the description has to carry the match.
    sku = by_id["SNK-KURKURE-MASALA-20"]
    b.add(
        "buyer_code",
        fresh,
        code_description(sku),
        status=M.MATCHED,
        sku_id=sku.sku_id,
        qty=Decimal(2),
        language=EN,
        code="FB-10999",
        tags=["unknown_code"],
        text=po_line("FB-10999", code_description(sku), 2, "CS"),
    )
    b.add(
        "buyer_code",
        fresh,
        "LAYS 52G",
        status=M.AMBIGUOUS,
        sku_id=None,
        qty=Decimal(3),
        language=EN,
        code=foreign_code,
        acceptable=["SNK-LAYS-CLASSIC-20", "SNK-LAYS-MAGIC-20"],
        tags=["foreign_code"],
        text=po_line(foreign_code, "LAYS 52G", 3, "CS"),
    )
    b.add(
        "buyer_code",
        daily,
        "AMUL BUTTER 100G",
        status=M.NO_MATCH,
        sku_id=None,
        qty=Decimal(2),
        language=EN,
        code="DN-0999",
        tags=["unknown_code", "out_of_catalogue"],
        text=po_line("DN-0999", "AMUL BUTTER 100G", 2, "CS"),
    )


def _unit_missing_cases(b: _Builder) -> None:
    pool = [s for s in b.world.catalogue.skus if s.pieces_per_case > 1]
    for sku in b.rng.sample(pool, 24):
        latin = [a for a in sku.aliases if not is_devanagari(a) and not a[-1].isdigit()]
        product = b.rng.choice(latin) if latin else b.rng.choice(sku.aliases)
        qty = Decimal(b.rng.choice([2, 3, 4, 5, 6, 10, 12, 20, 24]))
        b.add(
            "unit_missing",
            b.any_shop(product),
            product,
            status=M.UNIT_MISSING,
            sku_id=sku.sku_id,
            unit=None,
            qty=qty,
        )


def _out_of_catalogue_cases(b: _Builder) -> None:
    for product in OUT_OF_CATALOGUE:
        unit = b.rng.choice([UnitKind.CASE, UnitKind.PIECE, UnitKind.DOZEN])
        language = _language_of(product, EN if product[0].isupper() else HL)
        b.add(
            "no_match",
            b.any_shop(product),
            product,
            status=M.NO_MATCH,
            sku_id=None,
            unit=unit,
            language=language,
            tags=["out_of_catalogue"],
        )


def build_matching_cases(world: World) -> list[MatchingCase]:
    """All matching cases with a stratified 60/40 dev/test split."""
    b = _Builder(world)
    _alias_cases(b)
    _ambiguous_cases(b)
    _learned_alias_cases(b)
    _buyer_code_cases(b)
    _unit_missing_cases(b)
    _out_of_catalogue_cases(b)
    splits = assign_splits(
        b.cases,
        key=lambda c: c.case_id,
        stratum=lambda c: f"{c.expected_status}|{c.tags[0]}",
    )
    return [c.model_copy(update={"split": splits[c.case_id]}) for c in b.cases]
