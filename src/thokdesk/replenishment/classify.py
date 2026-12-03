"""SKU classification: ABC by sales value and the SBC demand pattern by ADI and CV².

Demand pattern follows Syntetos, Boylan and Croston (2005): ADI cut-off 1.32 and CV² cut-off 0.49
(research notes, section 2). ADI is the number of periods divided by the number of non-zero
periods; CV² is the squared coefficient of variation (population) of the non-zero demand sizes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from thokdesk.replenishment.codes import AbcClass, DemandPattern

ADI_CUTOFF = 1.32
CV2_CUTOFF = 0.49


@dataclass(frozen=True)
class PatternStats:
    """ADI, CV² and the resulting SBC class for one demand series."""

    adi: float  # periods per non-zero period; inf when there is no demand
    cv2: float
    pattern: DemandPattern
    periods: int
    nonzero_periods: int


def classify_pattern(adi: float, cv2: float) -> DemandPattern:
    """Map ADI and CV² to smooth / erratic / intermittent / lumpy with the SBC cut-offs."""
    frequent = adi < ADI_CUTOFF
    steady = cv2 < CV2_CUTOFF
    if frequent:
        return DemandPattern.SMOOTH if steady else DemandPattern.ERRATIC
    return DemandPattern.INTERMITTENT if steady else DemandPattern.LUMPY


def demand_pattern(pieces: Sequence[int]) -> PatternStats:
    """Compute ADI, CV² and the SBC class of a demand series (pieces per period)."""
    y = np.asarray(pieces, dtype=float)
    nonzero = y[y > 0]
    if nonzero.size == 0:
        return PatternStats(
            adi=float("inf"),
            cv2=0.0,
            pattern=DemandPattern.NO_DEMAND,
            periods=int(y.size),
            nonzero_periods=0,
        )
    adi = y.size / nonzero.size
    mean = float(nonzero.mean())
    cv2 = float(nonzero.var() / mean**2)
    return PatternStats(
        adi=float(adi),
        cv2=cv2,
        pattern=classify_pattern(adi, cv2),
        periods=int(y.size),
        nonzero_periods=int(nonzero.size),
    )


def abc_classes(
    values_paise: Mapping[str, int], *, a_share: float = 0.80, b_share: float = 0.95
) -> dict[str, AbcClass]:
    """Classify SKUs by sales value: A up to ``a_share`` of value, B up to ``b_share``, C rest.

    SKUs are ranked by value (ties broken by SKU id). A SKU's class is decided by the cumulative
    share *before* it, so the top SKU is always A. SKUs with zero value are C.
    """
    total = sum(max(0, v) for v in values_paise.values())
    ranked = sorted(values_paise.items(), key=lambda kv: (-kv[1], kv[0]))
    classes: dict[str, AbcClass] = {}
    cumulative = 0
    for sku_id, value in ranked:
        if value <= 0 or total == 0:
            classes[sku_id] = AbcClass.C
            continue
        share_before = cumulative / total
        if share_before < a_share:
            classes[sku_id] = AbcClass.A
        elif share_before < b_share:
            classes[sku_id] = AbcClass.B
        else:
            classes[sku_id] = AbcClass.C
        cumulative += value
    return classes
