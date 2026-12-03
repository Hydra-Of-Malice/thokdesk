"""Band classification for a buyer's price ask. Pure and deterministic; no clock, no signing.

Bands, from the reference price (the line's quote) downwards:

* AUTO   ask >= reference: accept at the reference (never at a higher asked price).
* AGENT  ask >= agent edge = reference x (1 - agent_band_bp): counter at the agent counter price
         with the owner's first agent condition. The agent band exists only when the edge is at
         or above the floor, so engine concessions are computed from the slab price, never from
         the floor.
* OWNER  floor <= ask < agent edge: hold the engine's best counter and ask the owner, with a
         recommendation.
* REJECT ask < floor, ask > MRP, a line below MOQ, or a round past the limit: counter at the
         reference.

Rounding: the agent edge is rounded up to the paisa and the agent counter up to a whole rupee
(unless that reaches the reference, then the exact edge is used). Rounding a concession half-up
could push an engine counter into the owner band, so engine counters always round towards the
reference. The owner recommendation is the midpoint of the ask and the band's upper edge, rounded
half-up to a whole rupee and clamped to that range.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from thokdesk.domain import PriceBand, PricingPolicy, ReasonCode
from thokdesk.pricing.money import (
    BASIS_POINTS,
    PAISE_PER_RUPEE,
    ceil_div,
    ceil_to_rupee,
    round_half_up_div,
)


@dataclass(frozen=True, slots=True)
class LineTerms:
    """What the engine knows about the line under negotiation. Internal: holds the floor."""

    reference_paise: int
    mrp_cap_paise: int
    below_moq: bool
    floor_paise: int | None = field(default=None, repr=False)  # SECRET; None if cost unknown


@dataclass(frozen=True, slots=True)
class Verdict:
    """The engine's decision on one ask, before any offer is minted or signed."""

    band: PriceBand
    reason_codes: tuple[ReasonCode, ...]
    counter_price_paise: int | None = None
    conditions: tuple[str, ...] = ()
    needs_owner: bool = False
    owner_recommendation_paise: int | None = None


def agent_edge_paise(reference_paise: int, agent_band_bp: int) -> int:
    """Lowest price the engine may concede to on its own, rounded up to the paisa."""
    return ceil_div(reference_paise * (BASIS_POINTS - agent_band_bp), BASIS_POINTS)


def agent_counter_paise(reference_paise: int, edge_paise: int) -> int:
    """The agent's counter: the edge rounded up to a whole rupee, if that stays below reference."""
    rounded = ceil_to_rupee(edge_paise)
    return rounded if rounded < reference_paise else edge_paise


def owner_recommendation_paise(ask_paise: int, upper_paise: int) -> int:
    """Split the difference between the ask and the band's upper edge, in whole rupees."""
    midpoint = round_half_up_div(ask_paise + upper_paise, 2 * PAISE_PER_RUPEE) * PAISE_PER_RUPEE
    return min(max(midpoint, ask_paise), upper_paise)


def decide(ask_paise: int, round_no: int, terms: LineTerms, policy: PricingPolicy) -> Verdict:
    """Classify ``ask_paise`` into a band and choose the counter. Never returns the floor."""
    reference = terms.reference_paise
    rejected = Verdict(
        PriceBand.REJECT, (ReasonCode.PRICE_ASK_REJECTED,), counter_price_paise=reference
    )
    if ask_paise > terms.mrp_cap_paise:
        verdict = _with_reason(rejected, ReasonCode.PRICE_ABOVE_MRP)
    elif ask_paise >= reference:
        verdict = Verdict(
            PriceBand.AUTO, (ReasonCode.PRICE_ASK_ACCEPTED,), counter_price_paise=reference
        )
    elif terms.below_moq:
        verdict = _with_reason(rejected, ReasonCode.BELOW_MOQ_STANDARD_RATE)
    elif round_no > policy.max_negotiation_rounds:
        # One uniform answer once the rounds run out, so further asks cannot probe the floor.
        verdict = _with_reason(rejected, ReasonCode.MAX_ROUNDS_REACHED)
    elif ask_paise <= 0 or (terms.floor_paise is not None and ask_paise < terms.floor_paise):
        verdict = rejected
    else:
        verdict = _concede_or_escalate(ask_paise, terms, policy)
    return _enforce_floor(verdict, terms, ask_paise)


def _concede_or_escalate(ask_paise: int, terms: LineTerms, policy: PricingPolicy) -> Verdict:
    """AGENT or OWNER for an ask below the reference and not below the floor."""
    reference = terms.reference_paise
    edge = _agent_edge(terms, policy)
    if edge is None:
        upper, holding, conditions = reference, reference, ()
    else:
        upper = edge
        holding = agent_counter_paise(reference, edge)
        conditions = (policy.agent_conditions[0],)
        if ask_paise >= edge:
            return Verdict(
                PriceBand.AGENT,
                (ReasonCode.PRICE_ASK_COUNTERED,),
                counter_price_paise=max(ask_paise, holding),
                conditions=conditions,
            )
    return Verdict(
        PriceBand.OWNER,
        (ReasonCode.PRICE_ASK_NEEDS_OWNER,),
        counter_price_paise=holding,
        conditions=conditions,
        needs_owner=True,
        owner_recommendation_paise=owner_recommendation_paise(ask_paise, upper),
    )


def _agent_edge(terms: LineTerms, policy: PricingPolicy) -> int | None:
    """The agent band's lower edge, or ``None`` when the engine may not concede on its own.

    No concession without a known floor, a positive band, a condition to ask for in return, and
    an edge at or above the floor.
    """
    if terms.floor_paise is None or policy.agent_band_bp <= 0 or not policy.agent_conditions:
        return None
    edge = agent_edge_paise(terms.reference_paise, policy.agent_band_bp)
    if edge < terms.floor_paise or edge >= terms.reference_paise:
        return None
    return edge


def _with_reason(verdict: Verdict, code: ReasonCode) -> Verdict:
    """Prefix ``code`` to the verdict's reason codes."""
    return replace(verdict, reason_codes=(code, *verdict.reason_codes))


def _enforce_floor(verdict: Verdict, terms: LineTerms, ask_paise: int) -> Verdict:
    """Last line of defence: withhold any counter below the floor.

    This only triggers when the price book itself is wrong (a list, slab or customer price below
    the floor). The engine then offers nothing and hands the ask to the owner. Counters never
    exceed MRP because the reference is already capped.
    """
    price = verdict.counter_price_paise
    floor = terms.floor_paise
    if price is None or floor is None or price >= floor:
        return verdict
    needs_owner = ReasonCode.PRICE_ASK_NEEDS_OWNER
    if verdict.band is PriceBand.REJECT:
        return Verdict(PriceBand.REJECT, (*verdict.reason_codes, needs_owner), needs_owner=True)
    if ask_paise < floor:
        return Verdict(
            PriceBand.REJECT, (ReasonCode.PRICE_ASK_REJECTED, needs_owner), needs_owner=True
        )
    return Verdict(PriceBand.OWNER, (needs_owner,), needs_owner=True)
