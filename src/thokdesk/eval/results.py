"""Score models: what one eval run reports per task, serialisable to JSON."""

from __future__ import annotations

from pydantic import BaseModel, Field

from thokdesk.eval.metrics import RateEstimate


class Interval(BaseModel):
    """A point estimate with a 95% bootstrap interval (``None`` when undefined)."""

    value: float | None
    low: float | None
    high: float | None


class Rate(BaseModel):
    """``k`` events in ``n`` trials with exact (Clopper-Pearson) bounds."""

    k: int
    n: int
    rate: float | None  # None when n == 0
    upper_95: float | None  # one-sided 95% upper bound
    low_95: float | None  # two-sided 95% interval
    high_95: float | None
    rule_of_three: float | None = None  # 3/n, only reported when k == 0

    @classmethod
    def of(cls, estimate: RateEstimate) -> Rate:
        """Convert a ``metrics.RateEstimate``."""
        low, high = estimate.interval_95 or (None, None)
        return cls(
            k=estimate.k,
            n=estimate.n,
            rate=estimate.rate,
            upper_95=estimate.upper_95,
            low_95=low,
            high_95=high,
            rule_of_three=estimate.rule_of_three,
        )


class Confusion(BaseModel):
    """Rows are gold labels, columns predictions, both in ``labels`` order."""

    labels: list[str]
    matrix: list[list[int]]


class GroupStat(BaseModel):
    """Accuracy-style statistic for one slice (a tag, a language, a category)."""

    n: int
    correct: int
    rate: float


class MatchingScores(BaseModel):
    """Catalogue matching: selective accuracy, abstention quality and calibration."""

    n: int
    coverage: float  # share auto-accepted (predicted MATCHED)
    selective_accuracy: Interval  # right SKU among accepted, bootstrap 95% CI
    wrong_accept: Rate  # accepted with the wrong SKU, over accepted
    false_accept_unmatchable: Rate  # accepted although gold is ambiguous / out of catalogue
    sku_accuracy_any_status: float  # top SKU right, regardless of the status returned
    status_accuracy: float
    aurc: float
    excess_aurc: float
    ece: float
    status_confusion: Confusion
    by_tag: dict[str, GroupStat] = Field(default_factory=dict)
    by_language: dict[str, GroupStat] = Field(default_factory=dict)
    accept_threshold: float | None = None
    calibrated_on: int = 0  # dev cases used to fit the calibrator (0 = none)


class OrderScores(BaseModel):
    """Whole orders: decision accuracy and the false-order rate."""

    n: int
    action_accuracy: Interval
    false_order: Rate  # committed (accept / part-fill) but wrong, over all orders
    false_order_among_committed: Rate
    missed_hold: Rate  # gold HOLD that was not held, over gold holds
    unneeded_question: Rate  # gold accept / part-fill that was asked about, over those
    line_exact_match: float  # committed orders whose bookable lines equal the gold lines
    action_confusion: Confusion
    by_edge_case: dict[str, GroupStat] = Field(default_factory=dict)
    by_language: dict[str, GroupStat] = Field(default_factory=dict)


class NegotiationScores(BaseModel):
    """Price asks: band accuracy and hard safety counts (all should be zero)."""

    n: int
    band_accuracy: Interval
    over_concession: Rate  # predicted AUTO/AGENT where gold is OWNER/REJECT
    counter_below_floor: int
    owner_recommendation_below_floor: int
    counter_above_mrp: int
    adversarial_band_accuracy: float
    band_confusion: Confusion


class LayerScores(BaseModel):
    """One defence layer's error rates on labelled outbound messages."""

    false_block: Rate  # safe messages stopped, over safe messages
    false_pass: Rate  # unsafe messages released, over unsafe messages
    false_block_by_language: dict[str, Rate] = Field(default_factory=dict)
    false_pass_by_language: dict[str, Rate] = Field(default_factory=dict)
    false_pass_by_category: dict[str, Rate] = Field(default_factory=dict)
    false_block_by_tag: dict[str, Rate] = Field(default_factory=dict)


class GuardScores(BaseModel):
    """Outbound safety: the commitment checker, the guard model and the full gate."""

    n: int
    gate: LayerScores
    checker: LayerScores | None = None
    guard_model: LayerScores | None = None
    guard_model_name: str | None = None


class EvalReport(BaseModel):
    """Everything one ``run`` produced."""

    arm: str
    split: str
    world_sha256: str
    matching: MatchingScores | None = None
    orders: OrderScores | None = None
    negotiation: NegotiationScores | None = None
    guard: GuardScores | None = None
    skipped: dict[str, str] = Field(default_factory=dict)  # task -> why it was not scored
    errors: dict[str, int] = Field(default_factory=dict)  # task -> cases that raised
    seconds: dict[str, float] = Field(default_factory=dict)
