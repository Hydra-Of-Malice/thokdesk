"""Tunable thresholds for the decision engine.

Every number that changes what ``decide`` does lives here, with a documented default, so the
owner (or the eval harness) can change a threshold without touching code.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class RulesPolicy(BaseModel):
    """Owner-set thresholds used by :func:`thokdesk.rules.decide`.

    Defaults follow ``docs/module-contracts.md`` and the research notes. They are synthetic and
    must be confirmed with the distributor.
    """

    model_config = ConfigDict(frozen=True)

    anomaly_max_multiplier: float = Field(default=3.0, gt=1.0, le=100.0)
    """Ask when the requested pieces exceed this multiple of the shop's largest past quantity."""

    anomaly_median_multiplier: float = Field(default=5.0, gt=1.0, le=100.0)
    """Ask when the requested pieces exceed this multiple of the shop's median past quantity."""

    anomaly_min_times_ordered: int = Field(default=1, ge=1, le=1000)
    """History is used for anomaly checks only after the shop bought the SKU this many times."""

    overdue_grace_days: int = Field(default=7, ge=0, le=365)
    """Hold when the oldest unpaid invoice is more than this many days past its due date.
    ``Invoice.due_on`` already includes the customer's credit days, so they are not added again."""

    part_fill_whole_units: bool = True
    """Round a part-fill down to whole units of the unit ordered (4 peti, not 4 peti + 7 pcs).
    If less than one unit is available, the line is out of stock."""

    ask_on_forwarded: bool = True
    """Treat a forwarded order like a possible duplicate and ask whether it is a new order."""

    max_clarification_options: int = Field(default=3, ge=1, le=3)
    """Options per clarification. WhatsApp allows at most three reply buttons."""

    min_option_share: float = Field(default=0.05, ge=0.0, le=1.0)
    """A candidate product is offered as an option only if the matcher gives it at least this
    share; a near-zero candidate is noise, not a choice."""

    button_label_max_chars: int = Field(default=20, ge=4, le=20)
    """Longest option label. WhatsApp reply-button titles are limited to 20 characters."""
