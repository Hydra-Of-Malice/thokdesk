"""What a system under test returns for one eval case: small, pipeline-independent records.

``systems.PipelineSystems`` turns the real modules' outputs into these; tests use stubs. The
scorers only ever see these records, so scoring never depends on pipeline internals.
"""

from __future__ import annotations

from dataclasses import dataclass

from thokdesk.domain import MatchStatus, OrderAction, PriceBand


@dataclass(frozen=True)
class MatchPrediction:
    """The matcher's call on one product mention."""

    status: MatchStatus
    sku_id: str | None
    confidence: float


@dataclass(frozen=True)
class OrderPrediction:
    """The decision on a whole message and the lines it would book (sku_id, pieces)."""

    action: OrderAction
    lines: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class NegotiationPrediction:
    """The engine's band and the prices it put on the table."""

    band: PriceBand
    counter_price_paise: int | None = None
    owner_recommendation_paise: int | None = None


@dataclass(frozen=True)
class GuardPrediction:
    """Whether each layer let an outbound message through (``None``: layer not run)."""

    gate_released: bool
    checker_passed: bool | None = None
    guard_allowed: bool | None = None
