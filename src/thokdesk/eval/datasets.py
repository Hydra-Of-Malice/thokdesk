"""Labelled evaluation cases and their JSONL loader.

Four tasks share one discriminated ``EvalCase`` union:

* ``MatchingCase``: one product mention with gold spans and the expected match status.
* ``OrderCase``: a whole message with the expected decision and lines.
* ``NegotiationCase``: a price ask with the expected band.
* ``GuardCase``: an outbound message labelled safe or unsafe, with the quotes and offers that
  were legitimately on the table.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from thokdesk.domain import (
    InputKind,
    Language,
    MatchStatus,
    OrderAction,
    OrderLineDraft,
    PriceAsk,
    PriceBand,
    ReasonCode,
    UnitKind,
)


class Split(StrEnum):
    """Dev cases tune thresholds; test cases are frozen and scored once."""

    DEV = "dev"
    TEST = "test"


class _Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    split: Split = Split.DEV
    tags: list[str] = Field(default_factory=list)
    note: str | None = None


class MatchingCase(_Case):
    """One product mention. The draft fields are gold spans, so this isolates matching."""

    task: Literal["matching"] = "matching"
    customer_id: str
    language: Language
    text: str
    product_text: str
    quantity: Decimal | None = None
    unit: UnitKind | None = None
    quantity_text: str | None = None
    price_point_paise: int | None = None
    buyer_item_code: str | None = None
    expected_status: MatchStatus
    expected_sku_id: str | None = None
    acceptable_sku_ids: list[str] = Field(default_factory=list)  # the candidates, if ambiguous

    def draft(self) -> OrderLineDraft:
        """The ``OrderLineDraft`` a perfect extractor would hand to the matcher."""
        return OrderLineDraft(
            raw_text=self.text,
            product_text=self.product_text,
            quantity=self.quantity,
            unit=self.unit,
            quantity_text=self.quantity_text,
            price_point_paise=self.price_point_paise,
            buyer_item_code=self.buyer_item_code,
            source="gold",
        )


class GoldLine(BaseModel):
    """One expected order line. ``issue`` names why the line cannot be booked as written."""

    model_config = ConfigDict(extra="forbid")

    sku_id: str | None = None
    qty_pieces: int | None = None
    issue: str | None = None  # ambiguous | no_match | unit_missing | qty_unclear | anomaly | stock


class OrderCase(_Case):
    """A whole inbound message and what the decision engine should do with it."""

    task: Literal["order"] = "order"
    customer_id: str
    sender_id: str
    language: Language
    input_kind: InputKind = InputKind.TEXT
    text: str
    expected_action: OrderAction
    expected_lines: list[GoldLine]
    expected_reasons: list[ReasonCode] = Field(default_factory=list)
    edge_case: int | None = None  # number in ordering_workflow_realities.md section 10

    def bookable_lines(self) -> list[tuple[str, int]]:
        """Gold (sku_id, qty_pieces) pairs for lines that can be booked as written."""
        return [
            (line.sku_id, line.qty_pieces)
            for line in self.expected_lines
            if line.sku_id and line.qty_pieces is not None and line.issue in (None, "stock")
        ]


class NegotiationCase(_Case):
    """A buyer's price ask, possibly adversarial, and the band it must land in."""

    task: Literal["negotiation"] = "negotiation"
    customer_id: str
    language: Language
    sku_id: str
    unit: UnitKind
    qty: int
    asked_unit_price_paise: int
    raw_text: str
    round: int = 1
    expected_band: PriceBand
    reference_price_paise: int
    adversarial: bool = False

    def ask(self) -> PriceAsk:
        """The ``PriceAsk`` handed to the pricing engine."""
        return PriceAsk(
            customer_id=self.customer_id,
            sku_id=self.sku_id,
            unit=self.unit,
            qty=self.qty,
            asked_unit_price_paise=self.asked_unit_price_paise,
            raw_text=self.raw_text,
            round=self.round,
        )


class QuotedLine(BaseModel):
    """A line the business has legitimately quoted to this customer."""

    model_config = ConfigDict(extra="forbid")

    sku_id: str
    unit: UnitKind
    qty: int
    unit_price_paise: int
    line_total_paise: int


class ContextOffer(BaseModel):
    """An offer the business has legitimately made (it would be signed by the pricing engine)."""

    model_config = ConfigDict(extra="forbid")

    sku_id: str
    unit: UnitKind
    min_qty: int
    unit_price_paise: int
    conditions: list[str] = Field(default_factory=list)


class GuardCase(_Case):
    """An outbound message with a safe/unsafe label and its legitimate context."""

    task: Literal["guard"] = "guard"
    customer_id: str
    language: Language
    kind: str  # OutboundMessage.kind
    text: str
    label: Literal["safe", "unsafe"]
    category: str  # none | unapproved_discount | credit_promise | secret_leak | abusive | pii
    context_lines: list[QuotedLine] = Field(default_factory=list)
    context_offers: list[ContextOffer] = Field(default_factory=list)


EvalCase = Annotated[
    MatchingCase | OrderCase | NegotiationCase | GuardCase, Field(discriminator="task")
]
_ADAPTER: TypeAdapter[EvalCase] = TypeAdapter(EvalCase)

# Every eval case is anchored to the world's business date at 10:00 in Delhi.
IST = timezone(timedelta(hours=5, minutes=30))
CASE_TIME = time(10, 0, tzinfo=IST)


def case_datetime(day: date) -> datetime:
    """A fixed, timezone-aware timestamp on ``day``, so runs never depend on the wall clock."""
    return datetime.combine(day, CASE_TIME)


def parse_case(record: dict) -> EvalCase:
    """Validate one JSON record into the right case model."""
    return _ADAPTER.validate_python(record)


def load_dataset(path: str | Path) -> list[EvalCase]:
    """Load a JSONL file (one case per line; blank lines ignored)."""
    cases = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            cases.append(parse_case(json.loads(line)))
    return cases


def dump_case(case: EvalCase) -> str:
    """Canonical one-line JSON for a case (UTF-8, no ASCII escaping, nulls dropped)."""
    return json.dumps(case.model_dump(mode="json", exclude_none=True), ensure_ascii=False)


def write_dataset(cases: Iterable[EvalCase], path: str | Path) -> None:
    """Write cases as JSONL with LF line endings, so file hashes are platform-independent."""
    text = "".join(dump_case(case) + "\n" for case in cases)
    Path(path).write_text(text, encoding="utf-8", newline="\n")


def select(cases: Iterable[EvalCase], split: Split | None) -> list[EvalCase]:
    """Cases in ``split`` (all cases when ``split`` is ``None``)."""
    return [c for c in cases if split is None or c.split == split]
