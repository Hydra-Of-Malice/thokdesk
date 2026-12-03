"""Turn one scanned segment into order items: split it, pick each item's quantity, keep the rest.

Splitting. A segment with two or more quantities and product words between them holds several
items ("parle 2 peti maggi 3 peti"). If the segment ends on a product word the writer put
quantities first ("2 peti parle 3 peti maggi"), otherwise products first. Pieces without a
quantity are merged into a neighbour, so trailing words never become an item on their own.

Choosing. Per item, in order of preference:

1. a self-correction ("do peti... nahi teen kar do") takes the last count after the cue and
   inherits the earlier unit;
2. a multiplier ("x 24");
3. one count with a unit ("2 peti"); two different ones are ambiguous and give no quantity;
4. the last bare count ("Dettol saat", "Clg 200 x 12" keeps 200 as part of the name);
5. a weight or volume ("saade teen kilo jeera") when nothing else is there.

A range or conflict ("do-teen peti", "do (3) peti") gives no quantity but keeps the unit.
Descriptors (price points, "N wala", pack sizes, earlier bare numbers) stay in ``product_text``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal

from thokdesk.domain.enums import UnitKind
from thokdesk.parsing.mentions import Mention, MentionKind, Scan
from thokdesk.parsing.numbers import rupees_to_paise
from thokdesk.parsing.roles import Role, follows_product, has_product, token_roles
from thokdesk.parsing.tokens import Token, fold, join_tokens
from thokdesk.parsing.units import unit_for_key
from thokdesk.parsing.vocab import CORRECTION_WORDS, LOOSE_WORDS, PACK_WORDS

_COUNTISH = frozenset({MentionKind.COUNT, MentionKind.AMBIGUOUS, MentionKind.MULTIPLIER})
_DROPPED = frozenset(
    {
        MentionKind.ASK,
        MentionKind.MONEY,
        MentionKind.REFERENCE,
        MentionKind.PERCENT,
        MentionKind.TIME,
        MentionKind.SCHEME,
        MentionKind.SPEND,
    }
)
_DESCRIPTOR_KINDS = frozenset({MentionKind.PRICE_POINT, MentionKind.WALA})


@dataclass(slots=True)
class LineItem:
    """One order item read from a segment (before catalogue matching)."""

    product_text: str
    quantity: Decimal | None = None
    unit: UnitKind | None = None
    quantity_text: str | None = None
    price_point_paise: int | None = None
    asked_unit_price_paise: int | None = None
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class _Choice:
    chosen: Mention | None = None
    unit: UnitKind | None = None  # unit carried over from an earlier count
    unit_text: str | None = None
    dropped: set[int] = field(default_factory=set)  # ids of mentions removed from the name
    notes: list[str] = field(default_factory=list)


def _in_range(scan: Scan, first: int, last: int) -> list[Mention]:
    return [m for m in scan.mentions if first <= m.first < last]


def _is_strong(mention: Mention) -> bool:
    return mention.kind in (MentionKind.MULTIPLIER, MentionKind.AMBIGUOUS) or (
        mention.kind is MentionKind.COUNT and mention.unit is not None
    )


def quantity_mentions(mentions: list[Mention], roles: list[Role], first: int = 0) -> list[Mention]:
    """Mentions that can be an item's ordered quantity, in text order.

    ``first`` is the token index where the item (or segment) starts. When a count with a unit
    is present, a bare number is a quantity only if it ends a product name that has its own
    count ("parle do peti maggi teen"). Otherwise it is a pack size or variant kept in the
    product text:

    * after a count that opens the item: "4 peti tata tea premium 250", "15 peti lays 10";
    * inside the name, before the count: "agarbatti 20 sticks 2 cases", "5 star x 3 inners";
    * a column of rates or amounts next to the count.

    "N pack" next to a count in another unit is a pack size too ("maggi 12 pack - 1 peti").
    """
    strong = _without_pack_sizes([m for m in mentions if _is_strong(m)])
    bare = [m for m in mentions if m.is_bare_count]
    picked = strong + [m for m in bare if not strong or _bare_is_quantity(m, strong, roles, first)]
    if not picked:
        picked = [m for m in mentions if m.kind is MentionKind.MEASURE and not m.descriptor]
    return sorted(picked, key=lambda m: m.first)


def _without_pack_sizes(strong: list[Mention]) -> list[Mention]:
    """Drop "12 pack" counts when another count in a different unit says how many to send."""
    if len({m.unit for m in strong}) < 2:
        return strong
    kept = [m for m in strong if not (m.unit_text and fold(m.unit_text) in PACK_WORDS)]
    return kept or strong


def _bare_is_quantity(bare: Mention, strong: list[Mention], roles: list[Role], first: int) -> bool:
    if not follows_product(roles, bare.first):
        return False
    after = roles[bare.last] if bare.last < len(roles) else None
    if after is Role.PRODUCT and any(m.first > bare.first for m in strong):
        return False  # "agarbatti 20 sticks 2 cases"
    earlier = [m for m in strong if m.last <= bare.first]
    return not earlier or has_product(roles, first, earlier[-1].first)


def _split(scan: Scan, roles: list[Role]) -> list[tuple[int, int]]:
    whole = [(0, len(scan.tokens))]
    quantities = quantity_mentions(scan.mentions, roles)
    if len(quantities) < 2:
        return whole
    elements = [(m.first, True) for m in quantities] + [
        (i, False) for i, role in enumerate(roles) if role is Role.PRODUCT
    ]
    elements.sort()
    qty_first = not elements[-1][1]  # the segment ends on a product word
    starts: list[int] = [0]
    seen_product = seen_quantity = False
    for position, is_quantity in elements:
        if qty_first and is_quantity and seen_product:
            starts.append(position)
            seen_product = False
        elif not qty_first and not is_quantity and seen_quantity:
            starts.append(position)
            seen_quantity = False
        seen_product = seen_product or not is_quantity
        seen_quantity = seen_quantity or is_quantity
    ranges = list(zip(starts, [*starts[1:], len(scan.tokens)], strict=True))
    return _merge_without_quantity(ranges, quantities, qty_first)


def _merge_without_quantity(
    ranges: list[tuple[int, int]], quantities: list[Mention], qty_first: bool
) -> list[tuple[int, int]]:
    def has_quantity(span: tuple[int, int]) -> bool:
        return any(span[0] <= m.first < span[1] for m in quantities)

    merged: list[tuple[int, int]] = []
    carry: int | None = None  # start of a leading piece waiting for the next one (qty-first)
    for span in ranges:
        if has_quantity(span):
            start = carry if carry is not None else span[0]
            merged.append((start, span[1]))
            carry = None
        elif qty_first or not merged:
            carry = span[0] if carry is None else carry
        else:
            merged[-1] = (merged[-1][0], span[1])
    if carry is not None and merged:
        merged[-1] = (merged[-1][0], ranges[-1][1])
    return merged or [(ranges[0][0], ranges[-1][1])]


def _correction_index(scan: Scan, first: int, last: int, mentions: list[Mention]) -> int | None:
    for index in range(first, last):
        token = scan.tokens[index]
        is_cue = token.is_word and token.key in CORRECTION_WORDS
        if (
            is_cue
            and scan.mention_at(index) is None
            and any(m.first > index and m.kind in _COUNTISH for m in mentions)
        ):
            return index
    return None


def _choose(scan: Scan, roles: list[Role], first: int, last: int) -> _Choice:
    mentions = _in_range(scan, first, last)
    choice = _Choice()
    correction = _correction_index(scan, first, last, mentions)
    if correction is not None:
        after = [m for m in mentions if m.first > correction and m.kind in _COUNTISH]
        before = [m for m in mentions if m.first < correction and m.kind in _COUNTISH]
        chosen = after[-1]
        choice.chosen = chosen
        choice.dropped = {id(m) for m in before + after}
        choice.notes.append(f"self-correction: kept '{chosen.text}'")
        earlier_units = [m for m in before if m.unit is not None]
        if chosen.unit is None and earlier_units:
            choice.unit = earlier_units[-1].unit
            choice.unit_text = earlier_units[-1].unit_text
        return choice
    candidates = quantity_mentions(mentions, roles, first)
    multipliers = [m for m in candidates if m.kind is MentionKind.MULTIPLIER]
    strong = [m for m in candidates if _is_strong(m) and m.kind is not MentionKind.MULTIPLIER]
    bare = [m for m in candidates if m.is_bare_count]
    measures = [m for m in candidates if m.kind is MentionKind.MEASURE]
    group = multipliers or strong or measures
    if (group and len({m.value for m in group}) > 1) or len({m.unit for m in strong}) > 1:
        choice.dropped = {id(m) for m in multipliers + strong + measures}
        shown = multipliers + strong or measures
        choice.notes.append("several quantities: " + ", ".join(m.text for m in shown))
        return choice
    chosen = group[-1] if group else (bare[-1] if bare else None)
    if chosen is None:
        return choice
    choice.chosen = chosen
    choice.dropped = {id(m) for m in multipliers + strong} | {
        id(m) for m in bare if m.first > chosen.first
    }
    choice.dropped.add(id(chosen))
    same_value = [m for m in strong if m.value == chosen.value]
    if chosen.unit is None and same_value:  # "x 24" with a "24 | CS" column
        choice.unit, choice.unit_text = same_value[-1].unit, same_value[-1].unit_text
    return choice


def _product_tokens(
    scan: Scan, roles: list[Role], first: int, last: int, choice: _Choice
) -> list[Token]:
    loose = any(
        scan.tokens[i].is_word and scan.tokens[i].key in LOOSE_WORDS for i in range(first, last)
    )
    keep_chosen_measure = (
        choice.chosen is not None
        and choice.chosen.kind is MentionKind.MEASURE
        and not choice.chosen.spoken
        and not loose
    )
    kept: list[int] = []
    previous_mention: Mention | None = None
    for index in range(first, last):
        role = roles[index]
        mention = scan.mention_at(index)
        if mention is not None:
            keep = mention.kind not in _DROPPED and id(mention) not in choice.dropped
            if mention is choice.chosen:
                keep = keep_chosen_measure
            if keep:
                kept.append(index)
            previous_mention = mention
            continue
        descriptor_unit = (  # the "box" of "12 wala box"
            role is Role.UNIT
            and previous_mention is not None
            and previous_mention.kind in _DESCRIPTOR_KINDS
            and previous_mention.last == index
        )
        glued = role is Role.PUNCT and _glued_between(scan, kept, index, roles, last)
        if role in (Role.PRODUCT, Role.WALA) or descriptor_unit or glued:
            kept.append(index)
    return [scan.tokens[i] for i in kept]


def _glued_between(scan: Scan, kept: list[int], index: int, roles: list[Role], last: int) -> bool:
    """Punctuation glued to a kept word on both sides, as in "parle-g"."""
    if not kept or kept[-1] != index - 1 or index + 1 >= last:
        return False
    before, here, after = scan.tokens[index - 1], scan.tokens[index], scan.tokens[index + 1]
    if roles[index + 1] not in (Role.PRODUCT, Role.WALA, Role.MENTION):
        return False
    return before.end == here.start and here.end == after.start


def _stray_unit(scan: Scan, roles: list[Role], first: int, last: int) -> UnitKind | None:
    for index in range(first, last):
        if roles[index] is not Role.UNIT:
            continue
        prev = scan.mention_at(index - 1) if index > 0 else None
        if prev is not None and prev.kind in _DESCRIPTOR_KINDS:
            continue
        return unit_for_key(scan.tokens[index].key)
    return None


def _item(scan: Scan, roles: list[Role], first: int, last: int) -> LineItem:
    choice = _choose(scan, roles, first, last)
    mentions = _in_range(scan, first, last)
    product = join_tokens(_product_tokens(scan, roles, first, last, choice))
    item = LineItem(product_text=product.strip(" -,.:;!?…()"), notes=list(choice.notes))
    chosen = choice.chosen
    if chosen is not None:
        item.quantity_text = _quantity_text(chosen, choice)
        item.unit = choice.unit or chosen.unit
        if chosen.kind is MentionKind.AMBIGUOUS:
            values = " or ".join(str(v) for v in chosen.alternatives)
            item.notes.append(f"quantity unclear: {values}")
        else:
            item.quantity = chosen.value
    if item.quantity is None and item.unit is None:
        item.unit = _stray_unit(scan, roles, first, last)
    points = {m.price_point_paise for m in mentions if m.kind is MentionKind.PRICE_POINT}
    points.discard(None)
    if len(points) == 1:
        item.price_point_paise = points.pop()
    elif points:
        item.notes.append("several price points")
    asks = [m for m in mentions if m.kind is MentionKind.ASK]
    if asks:
        item.asked_unit_price_paise = rupees_to_paise(asks[0].value)
    spends = [m for m in mentions if m.kind is MentionKind.SPEND]
    if spends and item.quantity is None:
        item.notes.append(f"spend amount: '{spends[0].text}', quantity unclear")
    return item


def _quantity_text(chosen: Mention, choice: _Choice) -> str:
    if choice.unit is not None and chosen.unit is None and choice.unit_text:
        return f"{chosen.text} {choice.unit_text}"
    return chosen.text


def build_items(scan: Scan) -> list[LineItem]:
    """Split a scanned segment into items and read each one (see module docstring)."""
    if not scan.tokens:
        return []
    roles = token_roles(scan)
    return [_item(scan, roles, first, last) for first, last in _split(scan, roles)]


def choose_quantity(scan: Scan) -> Mention | None:
    """The single ordered-quantity mention of a whole scan, or ``None`` if missing or unclear."""
    if not scan.tokens:
        return None
    choice = _choose(scan, token_roles(scan), 0, len(scan.tokens))
    chosen = choice.chosen
    if chosen is None or chosen.kind is MentionKind.AMBIGUOUS:
        return None
    if choice.unit is not None and chosen.unit is None:
        return replace(chosen, unit=choice.unit, unit_text=choice.unit_text)
    return chosen
