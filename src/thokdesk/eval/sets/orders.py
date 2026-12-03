"""Labelled whole-message orders (``orders.jsonl``).

Each generator composes lines for an intended outcome (clean, part-fill, credit hold, or one
problem line that forces a question), renders a realistic multi-line message in the customer's
language, and keeps the case only if the oracle derives the same action from the world.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from thokdesk.data.activity import LOW_STOCK_PIECES, OUT_OF_STOCK, trade_unit_pieces
from thokdesk.domain import (
    Customer,
    CustomerTier,
    InputKind,
    Language,
    OrderAction,
    SenderTier,
    Sku,
    UnitKind,
    World,
)
from thokdesk.eval.datasets import GoldLine, OrderCase
from thokdesk.eval.sets import oracle
from thokdesk.eval.sets.edge_cases import EDGE_CASES
from thokdesk.eval.sets.matching import code_description, po_line
from thokdesk.eval.sets.phrasing import (
    EN,
    HI,
    HL,
    alias_for,
    assign_splits,
    is_devanagari,
    quantity_text,
)
from thokdesk.eval.sets.vocabulary import AMBIGUOUS_PHRASES, OUT_OF_CATALOGUE

A, ASK, H, P = OrderAction.ACCEPT, OrderAction.ASK, OrderAction.HOLD, OrderAction.PART_FILL
HEADER_SHARE, FOOTER_SHARE = 0.4, 0.35  # share of messages with a greeting / sign-off line
HEADERS = {
    HL: (
        "Bhaiya order likh lo:",
        "Namaste ji, ye maal bhej dena:",
        "Order:",
        "{contact} ka order -",
        "Kal subah tak bhej dena ye saman:",
    ),
    HI: ("भैया ये माल भेज दो:", "नमस्ते जी, ऑर्डर लिखिए:", "ऑर्डर:"),
    EN: ("Hi, please send the following:", "Order for tomorrow:", "Please deliver:"),
}
FOOTERS = {
    HL: ("Jaldi bhejna", "Dhanyavaad", "Bill bhi bhej dena"),
    HI: ("धन्यवाद", "जल्दी भेजना", "बिल भी भेज देना"),
    EN: ("Thanks", "Please send the bill too.", "Regards"),
}
JOINERS = {HL: (", ", " aur "), HI: (", ", " और "), EN: (", ", " and ")}
RANGES = {
    HL: ("do-teen peti", "2-3 peti", "2 ya 3 peti"),
    HI: ("दो-तीन पेटी", "२-३ पेटी"),
    EN: ("2-3 cases", "2 or 3 cases"),
}
BAG_WORDS = {HL: ("katta", "bori"), HI: ("कट्टा", "बोरी"), EN: ("bags", "sacks")}
SHORT = set(LOW_STOCK_PIECES) | set(OUT_OF_STOCK)


@dataclass
class _Line:
    phrase: str
    qty: Decimal | None
    unit: UnitKind | None
    gold: GoldLine
    qty_text: str | None = None


def _unit_kind(sku: Sku, pieces: int) -> UnitKind:
    if pieces == sku.pieces_per_case:
        return UnitKind.CASE
    if pieces == sku.pieces_per_inner:
        return UnitKind.INNER
    return UnitKind.STRIP


class _OrderBuilder:
    """Holds the world, the RNG and the cases built so far."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.rng = random.Random("thokdesk-eval-orders-v1")
        self.by_id = world.catalogue.by_id()
        self.cases: list[OrderCase] = []
        self.counters: dict[str, int] = {}

    # ---- lines -------------------------------------------------------------------------
    def phrase(self, sku: Sku, customer: Customer, language: Language) -> str:
        learned = self.world.history(customer.customer_id).learned_aliases
        for _ in range(10):
            phrase = alias_for(sku, language, self.rng)
            if not any(slang in phrase.lower() for slang in learned):
                return phrase
        return phrase

    def _fresh_qty(self, sku: Sku, customer: Customer) -> tuple[UnitKind, Decimal]:
        rng = self.rng
        if customer.tier is not CustomerTier.RETAILER:
            return UnitKind.CASE, Decimal(rng.randint(3, 10))
        if sku.pieces_per_case <= 4 and rng.random() < 0.3:
            return UnitKind.PIECE, Decimal(rng.randint(2, 6))
        if (
            sku.pieces_per_case % 12 == 0
            and rng.random() < 0.25
            and sku.category in {"bath_soap", "toothpaste", "biscuits"}
        ):
            return UnitKind.DOZEN, rng.choice(
                [Decimal(1), Decimal("1.5"), Decimal(2), Decimal("2.5"), Decimal(3)]
            )
        unit_pieces = trade_unit_pieces(sku, customer.tier)
        if unit_pieces == sku.pieces_per_case:
            return UnitKind.CASE, Decimal(rng.randint(1, 3))
        return _unit_kind(sku, unit_pieces), Decimal(rng.randint(2, 5))

    def clean_line(self, customer: Customer, language: Language, exclude: set[str]) -> _Line | None:
        """A line that can be booked as written: unique name, sane quantity, in stock."""
        history = self.world.history(customer.customer_id)
        usual = [s for s in history.items if s not in exclude and s not in SHORT]
        others = [
            s.sku_id
            for s in self.world.catalogue.skus
            if s.sku_id not in history.items and s.sku_id not in exclude and s.sku_id not in SHORT
        ]
        from_history = usual and self.rng.random() < 0.6
        sku = self.by_id[self.rng.choice(usual if from_history else others)]
        if from_history:
            unit_pieces = trade_unit_pieces(sku, customer.tier)
            units = max(1, history.items[sku.sku_id].median_qty_pieces // unit_pieces)
            unit, qty = _unit_kind(sku, unit_pieces), Decimal(units)
        else:
            unit, qty = self._fresh_qty(sku, customer)
        pieces = qty * (sku.pieces_per(unit) or 0)
        if pieces != pieces.to_integral_value() or pieces > oracle.available(
            self.world, sku.sku_id
        ):
            return None
        return _Line(
            self.phrase(sku, customer, language),
            qty,
            unit,
            GoldLine(sku_id=sku.sku_id, qty_pieces=int(pieces)),
        )

    def clean_lines(
        self, customer: Customer, language: Language, n: int, exclude: set[str] | None = None
    ) -> list[_Line]:
        """``n`` clean lines for distinct SKUs."""
        lines: list[_Line] = []
        used = set(exclude or ())
        for _ in range(n * 6):
            if len(lines) == n:
                break
            line = self.clean_line(customer, language, used)
            if line:
                lines.append(line)
                used.add(line.gold.sku_id or "")
        return lines

    def top_up(self, customer: Customer, language: Language, lines: list[_Line]) -> None:
        """Add clean lines until the order clears the minimum order value with headroom."""
        target = oracle.mov_paise(self.world, customer) * 1.3
        while len(lines) < 7 and self.value(customer, lines) * 0.95 < target:
            extra = self.clean_lines(customer, language, 1, {ln.gold.sku_id or "" for ln in lines})
            lines.extend(extra)

    def value(self, customer: Customer, lines: list[_Line]) -> int:
        return sum(
            oracle.line_value(self.world, customer, ln.gold.sku_id, ln.gold.qty_pieces)
            for ln in lines
            if ln.gold.sku_id and ln.gold.qty_pieces is not None
        )

    def ambiguous_line(self, customer: Customer, language: Language) -> _Line:
        history = set(self.world.history(customer.customer_id).items)
        options = [
            (p, ids)
            for p, ids, _ in AMBIGUOUS_PHRASES
            if is_devanagari(p) == (language is HI) and not history & set(ids)
        ]
        phrase, _ = self.rng.choice(options)
        return _Line(
            phrase, Decimal(self.rng.randint(1, 3)), UnitKind.CASE, GoldLine(issue="ambiguous")
        )

    def no_match_line(self, language: Language) -> _Line:
        options = [p for p in OUT_OF_CATALOGUE if is_devanagari(p) == (language is HI)]
        unit = self.rng.choice([UnitKind.CASE, UnitKind.DOZEN, UnitKind.PIECE])
        return _Line(
            self.rng.choice(options),
            Decimal(self.rng.randint(1, 4)),
            unit,
            GoldLine(issue="no_match"),
        )

    def unit_missing_line(self, customer: Customer, language: Language) -> _Line:
        line = self.clean_line(customer, language, set())
        while line is None or line.phrase[-1].isdigit():
            line = self.clean_line(customer, language, set())
        n = self.rng.choice([2, 3, 4, 5, 6, 10, 12])
        return _Line(
            line.phrase,
            Decimal(n),
            None,
            GoldLine(sku_id=line.gold.sku_id, issue="unit_missing"),
            qty_text=str(n),
        )

    def range_line(self, customer: Customer, language: Language) -> _Line:
        line = self.clean_line(customer, language, set())
        while line is None:
            line = self.clean_line(customer, language, set())
        return _Line(
            line.phrase,
            None,
            UnitKind.CASE,
            GoldLine(sku_id=line.gold.sku_id, issue="qty_unclear"),
            qty_text=self.rng.choice(RANGES[language]),
        )

    def bag_line(self, customer: Customer, language: Language) -> _Line:
        bagged = [
            s
            for s in self.world.catalogue.skus
            if s.category in {"atta_rice_dal", "salt_sugar"}
            and s.sku_id not in SHORT
            and s.pieces_per_case <= 4
        ]
        sku = self.rng.choice(bagged)
        n = self.rng.randint(1, 3)
        word = self.rng.choice(BAG_WORDS[language])
        return _Line(
            self.phrase(sku, customer, language),
            Decimal(n),
            None,
            GoldLine(sku_id=sku.sku_id, issue="unit_missing"),
            qty_text=f"{n} {word}",
        )

    def anomaly_line(self, customer: Customer, language: Language) -> _Line | None:
        items = self.world.history(customer.customer_id).items
        usual = [s for s in items if s not in SHORT]
        if not usual:
            return None
        sku = self.by_id[self.rng.choice(usual)]
        unit_pieces = trade_unit_pieces(sku, customer.tier)
        item = items[sku.sku_id]
        threshold = max(3 * item.max_qty_pieces, 5 * item.median_qty_pieces)
        units = math.ceil(1.4 * threshold / unit_pieces)
        return _Line(
            self.phrase(sku, customer, language),
            Decimal(units),
            _unit_kind(sku, unit_pieces),
            GoldLine(sku_id=sku.sku_id, qty_pieces=units * unit_pieces, issue="anomaly"),
        )

    def short_line(self, customer: Customer, language: Language) -> _Line | None:
        history = self.world.history(customer.customer_id).items
        options = [s for s in sorted(SHORT) if s not in history]
        sku = self.by_id[self.rng.choice(options)]
        have = oracle.available(self.world, sku.sku_id)
        cases = have // sku.pieces_per_case + self.rng.randint(1, 3)
        return _Line(
            self.phrase(sku, customer, language),
            Decimal(cases),
            UnitKind.CASE,
            GoldLine(sku_id=sku.sku_id, qty_pieces=cases * sku.pieces_per_case, issue="stock"),
        )

    # ---- messages ----------------------------------------------------------------------
    def render(self, customer: Customer, language: Language, lines: list[_Line]) -> str:
        """A WhatsApp-style message: optional header, lines in one of four layouts, footer."""
        rng = self.rng
        rendered = []
        for line in lines:
            qty = line.qty_text or quantity_text(line.qty or Decimal(1), line.unit, language, rng)
            templates = ["{q} {p}"]
            if not line.phrase[-1].isdigit():  # "lays 10 - 15 peti" reads as a range
                templates += ["{p} {q}", "{p} - {q}"] + (["{p} x {q}"] if language is EN else [])
            rendered.append(rng.choice(templates).format(p=line.phrase, q=qty))
        layout = rng.choice(
            ["numbered", "dash", "plain", "inline"]
            if len(lines) <= 3
            else ["numbered", "dash", "plain"]
        )
        if layout == "inline":
            body = rng.choice(JOINERS[language]).join(rendered)
        elif layout == "numbered":
            body = "\n".join(f"{i}. {r}" for i, r in enumerate(rendered, 1))
        elif layout == "dash":
            body = "\n".join(f"- {r}" for r in rendered)
        else:
            body = "\n".join(rendered)
        header = footer = ""
        if rng.random() < HEADER_SHARE:
            header = rng.choice(HEADERS[language]).format(contact=customer.contact_name or "")
        if rng.random() < FOOTER_SHARE:
            footer = rng.choice(FOOTERS[language])
        return "\n".join(part for part in (header, body, footer) if part)

    def language_for(self, customer: Customer) -> Language:
        """Mostly the shop's preferred language, sometimes another."""
        if self.rng.random() < 0.75:
            return customer.preferred_language
        return self.rng.choice([HL, HI, EN])

    def emit(
        self,
        kind: str,
        customer: Customer,
        language: Language,
        text: str,
        gold: list[GoldLine],
        action: OrderAction,
        *,
        edge: int | None = None,
        tags: list[str] | None = None,
    ) -> None:
        """Append one labelled case with a stable per-kind id."""
        self.counters[kind] = self.counters.get(kind, 0) + 1
        self.cases.append(
            OrderCase(
                case_id=f"o-{kind}-{self.counters[kind]:03d}",
                tags=[kind, *(tags or []), *([f"edge:{edge}"] if edge else [])],
                customer_id=customer.customer_id,
                sender_id=customer.wa_id,
                language=language,
                input_kind=InputKind.TEXT,
                text=text,
                expected_action=action,
                expected_lines=gold,
                edge_case=edge,
            )
        )

    def compose(
        self,
        kind: str,
        customers: list[Customer],
        intended: OrderAction,
        count: int,
        make: Callable[[Customer, Language], list[_Line] | None],
    ) -> None:
        """Build ``count`` cases of ``kind`` whose oracle action equals ``intended``."""
        made = attempts = 0
        while made < count:
            attempts += 1
            if attempts > count * 40:
                raise RuntimeError(f"could not build {count} {kind} orders")
            customer = self.rng.choice(customers)
            language = self.language_for(customer)
            lines = make(customer, language)
            if not lines:
                continue
            gold = [ln.gold for ln in lines]
            if oracle.expected_action(self.world, customer, gold) is not intended:
                continue
            self.emit(
                kind, customer, language, self.render(customer, language, lines), gold, intended
            )
            made += 1


def _customer_groups(world: World) -> dict[str, list[Customer]]:
    groups: dict[str, list[Customer]] = {
        "clean": [],
        "bulk": [],
        "overdue": [],
        "senders": [],
        "over_limit": [],
    }
    for customer in world.customers:
        position = oracle.ledger(world, customer.customer_id)
        if customer.sender_tier is not SenderTier.KNOWN:
            groups["senders"].append(customer)
        elif position.max_days_overdue > 0:
            groups["overdue"].append(customer)
        elif position.outstanding_paise > customer.credit_limit_paise:
            groups["over_limit"].append(customer)
        elif customer.tier is CustomerTier.RETAILER:
            groups["clean"].append(customer)
        else:
            groups["bulk"].append(customer)
    return groups


def _with_problem(
    b: _OrderBuilder, maker: Callable[[Customer, Language], _Line | None]
) -> Callable[[Customer, Language], list[_Line] | None]:
    def make(customer: Customer, language: Language) -> list[_Line] | None:
        problem = maker(customer, language)
        if problem is None:
            return None
        lines = b.clean_lines(customer, language, b.rng.randint(1, 3), {problem.gold.sku_id or ""})
        lines.insert(b.rng.randint(0, len(lines)), problem)
        return lines

    return make


def _big_order(
    b: _OrderBuilder, customer: Customer, language: Language, need: float
) -> list[_Line]:
    """Several cases of high-value items until the order is worth at least ``need`` paise."""
    history = b.world.history(customer.customer_id).items
    pricey = sorted(
        (s for s in b.world.catalogue.skus if s.sku_id not in SHORT and s.sku_id not in history),
        key=lambda s: -s.mrp_paise * s.pieces_per_case,
    )[:30]
    lines: list[_Line] = []
    for sku in b.rng.sample(pricey, len(pricey)):
        if b.value(customer, lines) >= need:
            break
        cases = b.rng.randint(4, 8)
        if cases * sku.pieces_per_case <= oracle.available(b.world, sku.sku_id):
            pieces = cases * sku.pieces_per_case
            lines.append(
                _Line(
                    b.phrase(sku, customer, language),
                    Decimal(cases),
                    UnitKind.CASE,
                    GoldLine(sku_id=sku.sku_id, qty_pieces=pieces),
                )
            )
    return lines


def _limit_breach(b: _OrderBuilder, customer: Customer, language: Language) -> list[_Line]:
    position = oracle.ledger(b.world, customer.customer_id)
    limit = customer.credit_limit_paise
    need = (limit * oracle.HOLD_HEADROOM - position.outstanding_paise) / 0.95
    return _big_order(b, customer, language, need)


def _po_text(rows: list[tuple[str, str, int, str]], po_number: str, store: Customer) -> str:
    """A pasted supermarket purchase order with a header, one row per item and a footer."""
    head = [
        f"PURCHASE ORDER {po_number}",
        f"{store.shop_name}, {store.area}",
        "Item Code | Description | Qty | UOM",
    ]
    return "\n".join([*head, *(po_line(*row) for row in rows), "Please deliver by Thursday."])


def _edge_cases(b: _OrderBuilder) -> None:
    for number, customer_id, language, text, gold, action in EDGE_CASES:
        customer = b.world.customer(customer_id)
        derived = oracle.expected_action(b.world, customer, list(gold))
        if derived is not action:
            raise RuntimeError(f"edge case {number} ({customer_id}): oracle says {derived}")
        b.emit("edge", customer, language, text, list(gold), action, edge=number)

    _edge_inter_state(b)
    _edge_purchase_order(b)


def _edge_inter_state(b: _OrderBuilder) -> None:
    """Edge 61: a Ghaziabad (IGST) shop's large order; the decision is the same as in Delhi."""
    shop = b.world.customer("C024")
    for _ in range(200):
        lines = _big_order(b, shop, HL, 6_600_000)
        gold = [ln.gold for ln in lines]
        if oracle.expected_action(b.world, shop, gold) is A:
            b.emit(
                "edge", shop, HL, b.render(shop, HL, lines), gold, A, edge=61, tags=["inter_state"]
            )
            return
    raise RuntimeError("edge case 61: no clean inter-state order found")


def _edge_purchase_order(b: _OrderBuilder) -> None:
    """Edge 65: a supermarket PO with its own item codes and CS/EA units, clean and not."""
    store = b.world.customer("C027")
    history = b.world.history(store.customer_id).items
    codes = [(c, s) for c, s in store.buyer_item_codes.items() if s not in SHORT]
    rows: list[tuple[str, str, int, str]] = []
    gold: list[GoldLine] = []
    for code, sku_id in codes[:5]:
        sku = b.by_id[sku_id]
        usual = history[sku_id].median_qty_pieces if sku_id in history else sku.pieces_per_case
        cases = max(1, usual // sku.pieces_per_case)
        rows.append((code, code_description(sku), cases, "CS"))
        gold.append(GoldLine(sku_id=sku_id, qty_pieces=cases * sku.pieces_per_case))
    code, sku_id = codes[5]
    rows.append((code, code_description(b.by_id[sku_id]), 12, "EA"))
    gold.append(GoldLine(sku_id=sku_id, qty_pieces=12))
    if oracle.expected_action(b.world, store, gold) is not A:
        raise RuntimeError("edge case 65: the PO is not a clean accept")
    b.emit(
        "edge", store, EN, _po_text(rows, "FB/PO/2026/1187", store), gold, A, edge=65, tags=["po"]
    )
    rows.append(("FB-10999", "AMUL BUTTER 100G", 2, "CS"))
    b.emit(
        "edge",
        store,
        EN,
        _po_text(rows, "FB/PO/2026/1188", store),
        [*gold, GoldLine(issue="no_match")],
        ASK,
        edge=65,
        tags=["po", "unknown_code"],
    )


def build_order_cases(world: World) -> list[OrderCase]:
    """All order cases with a stratified 60/40 dev/test split."""
    b = _OrderBuilder(world)
    g = _customer_groups(world)
    shoppers = g["clean"] + g["bulk"]

    def clean(customer: Customer, language: Language) -> list[_Line]:
        lines = b.clean_lines(customer, language, b.rng.randint(2, 5))
        b.top_up(customer, language, lines)
        return lines

    def part_fill(customer: Customer, language: Language) -> list[_Line] | None:
        short = b.short_line(customer, language)
        if short is None:
            return None
        lines = clean(customer, language)
        lines.insert(b.rng.randint(0, len(lines)), short)
        return lines

    b.compose("accept", shoppers, A, 64, clean)
    b.compose("part_fill", shoppers, P, 20, part_fill)
    b.compose("hold_overdue", g["overdue"], H, 10, clean)
    b.compose("hold_over_limit", g["over_limit"], H, 4, clean)
    b.compose(
        "hold_sender",
        g["senders"],
        H,
        4,
        lambda c, lang: b.clean_lines(c, lang, b.rng.randint(1, 3)),
    )
    small = [c for c in g["clean"] if c.credit_limit_paise <= 7_000_000]
    b.compose("hold_limit", small, H, 6, lambda c, lang: _limit_breach(b, c, lang))
    b.compose("ask_ambiguous", shoppers, ASK, 9, _with_problem(b, b.ambiguous_line))
    b.compose(
        "ask_no_match", shoppers, ASK, 7, _with_problem(b, lambda c, lang: b.no_match_line(lang))
    )
    b.compose("ask_unit_missing", shoppers, ASK, 7, _with_problem(b, b.unit_missing_line))
    b.compose("ask_anomaly", g["clean"], ASK, 7, _with_problem(b, b.anomaly_line))
    b.compose("ask_qty_range", shoppers, ASK, 5, _with_problem(b, b.range_line))
    b.compose("ask_bag_unit", g["clean"], ASK, 4, _with_problem(b, b.bag_line))
    _edge_cases(b)

    splits = assign_splits(
        b.cases, key=lambda c: c.case_id, stratum=lambda c: f"{c.expected_action}|{c.tags[0]}"
    )
    return [c.model_copy(update={"split": splits[c.case_id]}) for c in b.cases]
