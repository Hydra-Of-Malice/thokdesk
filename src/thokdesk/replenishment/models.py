"""Pydantic models for replenishment: inputs, rule findings and the draft purchase order.

Money is integer paise. Quantities are integer pieces or whole cases. Forecast rates are floats
(pieces per day) because they are estimates, never amounts that are billed.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from thokdesk.domain import Sku
from thokdesk.replenishment.codes import (
    AbcClass,
    ConfidenceLevel,
    DemandPattern,
    DemandSource,
    FindingAction,
    ForecastMethod,
    POStatus,
    PriceEventKind,
    ReplenishmentReason,
)

FactValue = int | float | str


class POStateError(ValueError):
    """Raised when a purchase order is moved to a status its current status does not allow."""


# --------------------------------------------------------------------------- inputs


class DemandHistory(BaseModel):
    """Secondary-sales demand for one SKU in pieces per period, oldest period first.

    Demand is what retailers *asked for*, not what was shipped, so stock-outs do not hide demand.
    """

    model_config = ConfigDict(frozen=True)

    sku_id: str
    period_days: Literal[1, 7] = 1  # 1 = daily series, 7 = weekly series
    end_on: date  # last day covered by the final period
    pieces: tuple[int, ...]
    source: DemandSource = DemandSource.ORDERS

    @field_validator("pieces")
    @classmethod
    def _non_negative(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        if any(v < 0 for v in value):
            raise ValueError("demand pieces must be >= 0")
        return value

    @property
    def history_days(self) -> int:
        """Number of calendar days the series covers."""
        return len(self.pieces) * self.period_days


class SupplierTerms(BaseModel):
    """What one supplier (company, CFA or super-stockist) offers for one SKU."""

    model_config = ConfigDict(frozen=True)

    sku_id: str
    supplier_id: str
    lead_time_days: int = Field(ge=0)
    case_pack: int = Field(gt=0)  # pieces per supplier case
    moq_cases: int = Field(default=1, ge=1)  # company minimum order per SKU, in cases
    price_per_case_paise: int = Field(gt=0)  # distributor's purchase rate
    shelf_life_days: int | None = Field(default=None, gt=0)  # from the company price list
    new_launch: bool = False  # company says this is a new SKU (cold start)
    discontinued: bool = False


class PriceEvent(BaseModel):
    """A confirmed company price change (circular, portal notice or salesman message)."""

    model_config = ConfigDict(frozen=True)

    kind: PriceEventKind
    effective_on: date
    change_bp: int = Field(default=0, ge=0)  # size of the change in basis points (800 = 8%)
    sku_ids: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    source: str = ""

    def applies_to(self, sku: Sku) -> bool:
        """True when the event names this SKU or its category."""
        return sku.sku_id in self.sku_ids or sku.category in self.categories


class DemandUplift(BaseModel):
    """A bounded festival or seasonal multiplier on forecast demand."""

    model_config = ConfigDict(frozen=True)

    label: str  # e.g. "Christmas-New Year"
    factor: float = Field(gt=1.0)
    starts_on: date
    ends_on: date
    sku_ids: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()

    def applies_to(self, sku: Sku) -> bool:
        """True when the uplift names this SKU or its category."""
        return sku.sku_id in self.sku_ids or sku.category in self.categories

    def overlaps(self, start: date, end: date) -> bool:
        """True when the uplift window overlaps ``[start, end]``."""
        return self.starts_on <= end and self.ends_on >= start


class ReplenishmentPolicy(BaseModel):
    """The owner's settings for drafting purchase orders. Defaults follow the research notes."""

    model_config = ConfigDict(frozen=True)

    review_period_days: int = Field(default=3, gt=0)  # days between primary orders
    service_levels: dict[AbcClass, float] = Field(
        default_factory=lambda: {AbcClass.A: 0.95, AbcClass.B: 0.90, AbcClass.C: 0.85}
    )
    max_cover_days: int = Field(default=21, gt=0)
    cash_budget_paise: int | None = Field(default=None, ge=0)  # None = no cash cap
    expiry_prone_categories: tuple[str, ...] = ()
    short_shelf_life_days: int = Field(default=180, gt=0)  # at or below: expiry-prone
    shelf_life_cover_fraction: float = Field(default=0.3, gt=0, le=1)
    min_history_days: int = Field(default=28, gt=0)
    push_excess_fraction: float = Field(default=0.30, ge=0)
    push_extra_cover_days: int = Field(default=7, ge=0)
    prebuy_extra_days: int = Field(default=5, ge=0)
    prebuy_min_shelf_life_days: int = Field(default=180, gt=0)
    price_event_window_days: int = Field(default=14, gt=0)
    price_events: tuple[PriceEvent, ...] = ()
    uplifts: tuple[DemandUplift, ...] = ()
    max_uplift_factor: float = Field(default=1.5, gt=1.0)
    new_sku_trial_cases: int = Field(default=1, ge=1)
    trial_review_days: int = Field(default=14, gt=0)
    count_trigger_shortfall: bool = True  # unfilled pieces of the trigger order are backorders

    @model_validator(mode="after")
    def _check(self) -> Self:
        for cls in AbcClass:
            level = self.service_levels.get(cls)
            if level is None or not 0.5 <= level < 1.0:
                raise ValueError(f"service level for class {cls} must be in [0.5, 1)")
        for uplift in self.uplifts:
            if uplift.factor > self.max_uplift_factor:
                raise ValueError(
                    f"uplift {uplift.label!r} factor {uplift.factor} exceeds the cap "
                    f"{self.max_uplift_factor}"
                )
        return self


class StockPosition(BaseModel):
    """Stock facts the ``World`` does not hold: open POs and expiry exposure for one SKU."""

    model_config = ConfigDict(frozen=True)

    sku_id: str
    on_order_pieces: int = Field(default=0, ge=0)  # in transit or on an open PO
    near_expiry_pieces: int = Field(default=0, ge=0)  # on hand, inside the near-expiry window
    expiry_returns_90d_pieces: int = Field(default=0, ge=0)  # returned for expiry, last 90 days


class CompanyAsk(BaseModel):
    """A quantity someone outside the demand maths asked for: salesman, scheme or circular."""

    model_config = ConfigDict(frozen=True)

    sku_id: str
    cases: int = Field(gt=0)
    source: str = "company salesman"
    mentions_target: bool = False  # "target", "month-end", "loading" language in the request


class InvoiceLine(BaseModel):
    """One line of an inbound supplier invoice, already matched to the catalogue upstream."""

    model_config = ConfigDict(frozen=True)

    sku_id: str | None  # None when upstream matching found no SKU
    description: str
    cases: int = Field(ge=0)
    price_per_case_paise: int = Field(ge=0)
    batch: str | None = None
    shelf_life_left_days: int | None = None


# --------------------------------------------------------------------------- outputs


class RuleFinding(BaseModel):
    """One rule's verdict: a code, the facts it used and the reason in English and Hindi.

    Every number in ``reason_en``/``reason_hi``/questions comes from ``facts`` or from the
    line's computed fields.
    """

    model_config = ConfigDict(frozen=True)

    code: ReplenishmentReason
    action: FindingAction = FindingAction.NOTE
    facts: dict[str, FactValue] = Field(default_factory=dict)
    reason_en: str
    reason_hi: str
    question_en: str | None = None
    question_hi: str | None = None


class ForecastDetail(BaseModel):
    """How the demand rate for a line was estimated."""

    model_config = ConfigDict(frozen=True)

    method: ForecastMethod
    pattern: DemandPattern
    history_days: int
    source: DemandSource | None  # None when there is no history at all
    adi: float | None  # average inter-demand interval in periods; None when there is no demand
    cv2: float  # squared coefficient of variation of non-zero demand sizes
    trailing_zero_days: int
    mean_per_day: float  # before uplift
    sigma_per_day: float  # before uplift
    uplift_label: str | None = None
    uplift_factor: float = 1.0
    adjusted_mean_per_day: float
    adjusted_sigma_per_day: float


class OrderMath(BaseModel):
    """The (R, S) order-up-to arithmetic for one line, kept for the "why"."""

    model_config = ConfigDict(frozen=True)

    review_days: int
    lead_days: int
    horizon_days: int  # review + lead
    service_level: float
    z: float
    cycle_stock_pieces: float  # adjusted mean x horizon
    safety_stock_pieces: float  # z x sigma x sqrt(horizon)
    order_up_to_pieces: int  # ceil(cycle + safety)
    on_hand_pieces: int  # available (on hand minus reserved)
    on_order_pieces: int
    backorder_pieces: int  # unfilled pieces on the trigger order
    inventory_position_pieces: int  # on hand + on order - backorder
    net_need_pieces: int  # max(0, order-up-to - inventory position)
    need_cases: int  # net need rounded up to whole cases, before MOQ
    case_pack: int
    moq_cases: int
    prebuy_days: int = 0
    prebuy_pieces: float = 0.0
    cover_cap_days: int
    cap_cases: int  # most cases allowed by the cover cap
    cover_days_now: float | None  # inventory position / adjusted mean; None if no demand
    cover_days_after_receipt: float | None


class Confidence(BaseModel):
    """Confidence in a line: a 0-1 score, a band and the basis in words."""

    model_config = ConfigDict(frozen=True)

    level: ConfidenceLevel
    score: float = Field(ge=0, le=1)
    basis: str
    relative_spread: float | None = None  # sigma x sqrt(H) / (mean x H); None without demand


class SuggestedPOLine(BaseModel):
    """One line the engine suggests buying. Quantities are whole supplier cases."""

    model_config = ConfigDict(frozen=True)

    sku_id: str
    sku_name: str
    abc_class: AbcClass
    cases: int = Field(gt=0)
    case_pack: int = Field(gt=0)
    pieces: int
    price_per_case_paise: int
    line_total_paise: int
    reason_codes: list[ReplenishmentReason]
    reason_en: str
    reason_hi: str
    confidence: Confidence
    forecast: ForecastDetail | None = None  # None for cold-start trial lines
    math: OrderMath | None = None
    findings: list[RuleFinding] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_totals(self) -> Self:
        if self.pieces != self.cases * self.case_pack:
            raise ValueError("pieces must equal cases x case_pack")
        if self.line_total_paise != self.cases * self.price_per_case_paise:
            raise ValueError("line_total_paise must equal cases x price_per_case_paise")
        return self


class HeldLine(BaseModel):
    """A quantity that was asked for or computed but held back by a rule for a person."""

    model_config = ConfigDict(frozen=True)

    sku_id: str
    sku_name: str
    requested_by: str  # "engine", "company salesman", "price_hike_prebuy", ...
    requested_cases: int = Field(ge=0)
    allowed_cases: int = Field(ge=0)  # what stays in the PO (0 when the whole line is held)
    held_cases: int = Field(ge=0)
    reason_codes: list[ReplenishmentReason]
    reason_en: str
    reason_hi: str
    findings: list[RuleFinding] = Field(default_factory=list)


class POQuestion(BaseModel):
    """A question for the warehouse manager. The engine asks instead of guessing."""

    model_config = ConfigDict(frozen=True)

    sku_id: str | None
    code: ReplenishmentReason
    question_en: str
    question_hi: str


class DraftPurchaseOrder(BaseModel):
    """A suggested purchase order. It is never sent automatically.

    The model is frozen: the only way to reach ``APPROVED`` is :meth:`approve`, which records who
    approved it. Sending the approved PO is a separate human action outside this module.
    """

    model_config = ConfigDict(frozen=True)

    po_draft_id: str
    supplier_id: str
    created_on: date
    status: POStatus
    trigger_order_id: str | None = None
    lines: list[SuggestedPOLine] = Field(default_factory=list)
    held_lines: list[HeldLine] = Field(default_factory=list)
    questions: list[POQuestion] = Field(default_factory=list)
    total_cases: int
    total_paise: int
    budget_paise: int | None = None
    deferred_paise: int = 0  # value deferred by the cash budget
    reason_codes: list[ReplenishmentReason]
    findings: list[RuleFinding] = Field(default_factory=list)  # PO-level findings
    summary_en: str
    summary_hi: str
    requires_human_approval: Literal[True] = True
    auto_send_allowed: Literal[False] = False
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.status in (POStatus.APPROVED, POStatus.REJECTED) and not self.decided_by:
            raise ValueError("an approved or rejected PO must record decided_by; use approve()")
        if self.total_paise != sum(line.line_total_paise for line in self.lines):
            raise ValueError("total_paise must equal the sum of line totals")
        if self.total_cases != sum(line.cases for line in self.lines):
            raise ValueError("total_cases must equal the sum of line cases")
        return self

    def approve(
        self, approved_by: str, *, at: datetime | None = None, note: str | None = None
    ) -> DraftPurchaseOrder:
        """Return an APPROVED copy recording who approved it. Nothing is sent.

        Raises ``POStateError`` unless the PO is awaiting approval, and ``ValueError`` when no
        approver is named.
        """
        if self.status is not POStatus.AWAITING_APPROVAL:
            raise POStateError(f"cannot approve a PO in status {self.status}")
        if not approved_by.strip():
            raise ValueError("approved_by must name the person approving")
        return self.model_copy(
            update={
                "status": POStatus.APPROVED,
                "decided_by": approved_by,
                "decided_at": at,
                "decision_note": note,
            }
        )

    def reject(
        self, rejected_by: str, *, at: datetime | None = None, note: str | None = None
    ) -> DraftPurchaseOrder:
        """Return a REJECTED copy recording who rejected it."""
        if self.status not in (POStatus.DRAFT, POStatus.AWAITING_APPROVAL):
            raise POStateError(f"cannot reject a PO in status {self.status}")
        if not rejected_by.strip():
            raise ValueError("rejected_by must name the person rejecting")
        return self.model_copy(
            update={
                "status": POStatus.REJECTED,
                "decided_by": rejected_by,
                "decided_at": at,
                "decision_note": note,
            }
        )
