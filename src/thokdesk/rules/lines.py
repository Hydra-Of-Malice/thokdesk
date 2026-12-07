"""Per-line decisions: a chain of gates, then stock and price.

Gates run in order and the first that fails turns the line into one clarification:
SKU match -> disputed reading (voice/photo) -> usable quantity -> quantity vs history. A line
that passes every gate gets a full fill, a part fill or out of stock, and its filled quantity
is priced by the quoter.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from thokdesk.domain import (
    Clarification,
    Language,
    LineStatus,
    MatchResult,
    MatchStatus,
    OrderLine,
    ReasonCode,
    Sku,
    UnitKind,
)
from thokdesk.rules import clarify, explain
from thokdesk.rules.context import DecisionContext
from thokdesk.rules.packs import pack_decision
from thokdesk.rules.policy import RulesPolicy
from thokdesk.rules.quantities import (
    QUANTITY_CODES,
    SKU_KNOWN_STATUSES,
    QuantityIssue,
    resolve_line,
)
from thokdesk.rules.quoter import Quoter

R = ReasonCode

# Line codes derived here; dropped and recomputed on every run so re-deciding is stable.
LINE_RULE_CODES = QUANTITY_CODES | {
    R.AMBIGUOUS_MATCH,
    R.PACK_SIZE_AMBIGUOUS,
    R.NO_MATCH,
    R.OUT_OF_STOCK,
    R.PART_FILLED,
    R.LIST_PRICE,
    R.CUSTOMER_PRICE,
    R.SLAB_PRICE,
    R.BELOW_MOQ_STANDARD_RATE,
    R.PRICE_ABOVE_MRP,
}
# Upstream codes (from intake/extraction) that mean "the reading itself is in doubt".
READING_CODES = frozenset({R.ASR_DISAGREEMENT, R.OCR_LOW_CONFIDENCE})
_REPLACED_MATCH_CODES = frozenset(
    {R.MATCHED_HIGH_CONFIDENCE, R.LOW_MATCH_CONFIDENCE, R.MATCHED_FROM_HISTORY, R.MATCHED_PACK_CUE}
)


@dataclass(frozen=True)
class LineEnv:
    """What every line decision needs, bundled once per ``decide`` call."""

    ctx: DecisionContext
    engine: Quoter
    skus: dict[str, Sku]
    policy: RulesPolicy
    language: Language


@dataclass
class LineOutcome:
    """A decided line, the question to ask about it (if any) and its explanation lines."""

    line: OrderLine
    question: Clarification | None = None
    notes: list[str] = field(default_factory=list)


def decide_line(line: OrderLine, env: LineEnv, remaining: dict[str, int]) -> LineOutcome:
    """Decide one line. ``remaining`` (pieces per SKU) is shared across the order's lines and
    is reduced by what this line fills, so two lines of one SKU cannot both take the same stock.
    """
    if line.status is LineStatus.REMOVED:
        return LineOutcome(line)
    cleaned = line.model_copy(
        update={
            "reason_codes": [c for c in line.reason_codes if c not in LINE_RULE_CODES],
            "filled_pieces": None,
            "quote": None,
            "status": LineStatus.PENDING,
        }
    )
    cleaned, pack_question = _pack_gate(cleaned, env, remaining)
    if pack_question is not None:
        return _ask(cleaned, R.PACK_SIZE_AMBIGUOUS, pack_question, "asking which pack or variant")
    unmatched = _match_gate(cleaned, env)
    if unmatched is not None:
        return unmatched
    resolved, issue = resolve_line(cleaned, env.skus)
    sku = env.skus[str(resolved.sku_id)]
    return (
        _reading_gate(resolved, env)
        or _quantity_gate(resolved, sku, issue, env)
        or _anomaly_gate(resolved, sku, env)
        or _fill_and_price(resolved, sku, env, remaining)
    )


def dedupe(codes: list[ReasonCode]) -> list[ReasonCode]:
    """Drop repeated codes, keeping first-seen order."""
    return list(dict.fromkeys(codes))


def _pack_gate(
    line: OrderLine, env: LineEnv, available: dict[str, int]
) -> tuple[OrderLine, Clarification | None]:
    match = line.match or MatchResult(status=MatchStatus.NO_MATCH)
    # These results carry an explicit SKU from a shop code, a choice button or an owner edit.
    if {R.MATCHED_BUYER_CODE, R.CUSTOMER_CONFIRMED, R.OWNER_EDITED}.intersection(
        match.reason_codes
    ) or any(candidate.features.get("buyer_code") for candidate in match.candidates):
        return line, None
    choice = pack_decision(line.draft, env.skus.values(), available, env.ctx.history)
    if choice is None:
        return line, None
    if choice.reason is not R.PACK_SIZE_AMBIGUOUS:
        sku_id = choice.options[0].sku_id
        if sku_id == match.sku_id and choice.reason is R.MATCHED_PACK_CUE:
            return line, None
        selected = match.model_copy(
            update={
                "sku_id": sku_id,
                "status": MatchStatus.MATCHED,
                "confidence": next((c.score for c in match.candidates if c.sku_id == sku_id), 0.0),
                "reason_codes": [choice.reason],
            }
        )
        codes = [c for c in line.reason_codes if c not in _REPLACED_MATCH_CODES]
        return line.model_copy(
            update={
                "sku_id": sku_id,
                "match": selected,
                "reason_codes": dedupe([*codes, choice.reason]),
            }
        ), None
    question = clarify.pack_question(line, choice.options, env.policy)
    return line.model_copy(update={"sku_id": None, "qty_pieces": None}), question


def _match_gate(line: OrderLine, env: LineEnv) -> LineOutcome | None:
    match = line.match
    status = match.status if match is not None else MatchStatus.NO_MATCH
    sku_id = line.sku_id or (match.sku_id if match is not None else None)
    if status in SKU_KNOWN_STATUSES and sku_id in env.skus:
        return None
    ambiguous = status is MatchStatus.AMBIGUOUS
    # A likely but uncertain best fit ("maggi": which pack?) is a choice to offer, not "not found".
    uncertain = match is not None and R.LOW_MATCH_CONFIDENCE in match.reason_codes
    question = clarify.sku_question(
        line, env.skus, with_candidates=ambiguous or uncertain, policy=env.policy
    )
    if ambiguous:
        note = "more than one product fits; asking the buyer to choose"
        return _ask(line, R.AMBIGUOUS_MATCH, question, note)
    if uncertain and question.options:
        note = "the best fit is not certain enough; asking the buyer to choose"
        return _ask(line, R.AMBIGUOUS_MATCH, question, note)
    return _ask(line, R.NO_MATCH, question, "no catalogue product is close enough; asking")


def _reading_gate(line: OrderLine, env: LineEnv) -> LineOutcome | None:
    code = next((c for c in line.reason_codes if c in READING_CODES), None)
    if code is None:
        return None
    question = clarify.reading_question(line, env.language, env.policy)
    return _ask(line, code, question, "the voice or photo readings disagree; asking to confirm")


def _quantity_gate(
    line: OrderLine, sku: Sku, issue: QuantityIssue | None, env: LineEnv
) -> LineOutcome | None:
    if issue is None:
        return None
    if issue.kind == "unit":
        question = clarify.unit_question(line, sku, env.language, env.policy)
    else:
        usual = env.ctx.history.items.get(sku.sku_id)
        question = clarify.quantity_question(line, sku, issue, usual, env.language, env.policy)
    return _ask(line, issue.code, question, f"{issue.detail}; asking", sku)


def _anomaly_gate(line: OrderLine, sku: Sku, env: LineEnv) -> LineOutcome | None:
    usual = env.ctx.history.items.get(sku.sku_id)
    pieces = line.qty_pieces
    policy = env.policy
    if usual is None or pieces is None or usual.times_ordered < policy.anomaly_min_times_ordered:
        return None
    if R.CUSTOMER_CONFIRMED in line.reason_codes:  # the buyer already confirmed this quantity
        return None
    largest, median = usual.max_qty_pieces, usual.median_qty_pieces
    over_max = largest > 0 and pieces > policy.anomaly_max_multiplier * largest
    over_median = median > 0 and pieces > policy.anomaly_median_multiplier * median
    if not (over_max or over_median):
        return None
    note = (
        f"{pieces} pieces is far above this shop's usual {median} "
        f"(largest so far {largest}); asking"
    )
    question = clarify.anomaly_question(line, sku, usual, env.language, policy)
    return _ask(line, R.QTY_ANOMALY, question, note, sku)


def _fill_and_price(
    line: OrderLine, sku: Sku, env: LineEnv, remaining: dict[str, int]
) -> LineOutcome:
    unit, pieces = line.unit, line.qty_pieces
    per_unit = sku.pieces_per(unit) if unit is not None else None
    if unit is None or pieces is None or per_unit is None:
        raise ValueError(f"line {line.line_no} reached the stock check unresolved")
    available = remaining.get(sku.sku_id, 0) if sku.active else 0
    if available >= pieces:
        filled = pieces
    elif env.policy.part_fill_whole_units:
        filled = available // per_unit * per_unit
    else:
        filled = available
    if sku.sku_id in remaining:
        remaining[sku.sku_id] -= filled
    ref = explain.line_ref(line, sku)

    if filled == 0:
        why = "is no longer stocked" if not sku.active else f"has {available} pieces available"
        out = line.model_copy(
            update={
                "status": LineStatus.OUT_OF_STOCK,
                "filled_pieces": 0,
                "reason_codes": dedupe([*line.reason_codes, R.OUT_OF_STOCK]),
            }
        )
        return LineOutcome(
            out, notes=[f"{ref}: out of stock ({pieces} pieces requested; the item {why})."]
        )

    # Quote in the unit ordered when the fill is whole units of it, otherwise in pieces.
    if filled % per_unit == 0:
        quote_unit, quote_qty = unit, filled // per_unit
    else:
        quote_unit, quote_qty = UnitKind.PIECE, filled
    quote = env.engine.quote_line(env.ctx.customer, sku.sku_id, quote_unit, quote_qty)
    codes = [*line.reason_codes, *quote.reason_codes]
    notes: list[str] = []
    status = LineStatus.OK
    if filled < pieces:
        status = LineStatus.PART_FILLED
        codes.append(R.PART_FILLED)
        notes.append(f"{ref}: only {filled} of {pieces} pieces in stock; part-fill offered.")
    if R.BELOW_MOQ_STANDARD_RATE in quote.reason_codes:
        notes.append(f"{ref}: below the minimum order quantity, so the standard rate applies.")
    priced = line.model_copy(
        update={
            "status": status,
            "filled_pieces": filled,
            "quote": quote,
            "reason_codes": dedupe(codes),
        }
    )
    return LineOutcome(priced, notes=notes)


def _ask(
    line: OrderLine,
    code: ReasonCode,
    question: Clarification,
    detail: str,
    sku: Sku | None = None,
) -> LineOutcome:
    updated = line.model_copy(
        update={
            "status": LineStatus.NEEDS_CLARIFICATION,
            "reason_codes": dedupe([*line.reason_codes, code]),
        }
    )
    return LineOutcome(updated, question, [f"{explain.line_ref(line, sku)}: {detail}."])
