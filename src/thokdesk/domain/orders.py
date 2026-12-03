"""Orders, order lines and everything between "what the buyer said" and "what we will ship"."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from thokdesk.domain.enums import (
    InputKind,
    Intent,
    Language,
    LineStatus,
    MatchStatus,
    OrderAction,
    OrderStatus,
    ReasonCode,
    UnitKind,
)
from thokdesk.domain.pricing import LineQuote, NegotiationOutcome


class QuantityMention(BaseModel):
    """A quantity found in text by the deterministic parser, e.g. "dhai darjan" -> 2.5 DOZEN."""

    text: str
    value: Decimal
    unit: UnitKind | None = None
    unit_text: str | None = None
    price_point_paise: int | None = None  # "₹10 wala" -> 1000 (a pack descriptor, not a price ask)
    start: int = 0
    end: int = 0


class OrderLineDraft(BaseModel):
    """One requested item as read from the message, before catalogue matching.

    The LLM may propose spans, but ``quantity`` and ``unit`` are always (re)derived by the
    deterministic parser from ``quantity_text``.
    """

    raw_text: str  # the whole line/span as written or heard
    product_text: str  # the product part only, e.g. "parle ji 5 wala"
    quantity: Decimal | None = None
    unit: UnitKind | None = None
    quantity_text: str | None = None  # e.g. "dhai peti"
    price_point_paise: int | None = None
    buyer_item_code: str | None = None  # from a PO, e.g. "MS-0457"
    asked_unit_price_paise: int | None = None  # a counter price stated for this line
    source: str = "rules"  # "rules" | "llm" | "merged"


class ExtractionResult(BaseModel):
    intent: Intent
    lines: list[OrderLineDraft] = Field(default_factory=list)
    language: Language
    notes: list[str] = Field(default_factory=list)
    reason_codes: list[ReasonCode] = Field(default_factory=list)


class MatchCandidate(BaseModel):
    sku_id: str
    score: float  # raw combined score
    features: dict[str, float] = Field(default_factory=dict)


class MatchResult(BaseModel):
    status: MatchStatus
    sku_id: str | None = None
    confidence: float = 0.0  # calibrated probability that ``sku_id`` is right
    candidates: list[MatchCandidate] = Field(default_factory=list)
    reason_codes: list[ReasonCode] = Field(default_factory=list)


class OrderLine(BaseModel):
    line_no: int
    draft: OrderLineDraft
    match: MatchResult | None = None
    sku_id: str | None = None
    unit: UnitKind | None = None
    qty_in_unit: Decimal | None = None
    qty_pieces: int | None = None  # requested, in pieces
    filled_pieces: int | None = None  # what stock allows
    quote: LineQuote | None = None
    status: LineStatus = LineStatus.PENDING
    reason_codes: list[ReasonCode] = Field(default_factory=list)


class Clarification(BaseModel):
    """A question the agent must ask instead of guessing."""

    line_no: int | None = None
    kind: str  # "sku" | "quantity" | "unit" | "asr" | "duplicate" | "other"
    heard_text: str
    options: list[str] = Field(default_factory=list)  # display labels (<= 20 chars for buttons)
    option_values: list[str] = Field(default_factory=list)  # sku_ids / quantities


class Order(BaseModel):
    order_id: str
    customer_id: str
    channel: str = "whatsapp"
    source_message_ids: list[str] = Field(default_factory=list)
    input_kind: InputKind
    language: Language
    lines: list[OrderLine] = Field(default_factory=list)
    status: OrderStatus = OrderStatus.RECEIVED
    version: int = 1  # bumped on every change; buttons carry it so stale taps are refused
    subtotal_paise: int = 0
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    negotiations: list[NegotiationOutcome] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class Decision(BaseModel):
    """Output of the rules engine for one order."""

    order: Order
    action: OrderAction
    clarifications: list[Clarification] = Field(default_factory=list)
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    explanation: list[str] = Field(default_factory=list)  # English, for the owner and logs
