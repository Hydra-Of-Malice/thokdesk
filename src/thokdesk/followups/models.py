"""Typed shapes for payment follow-ups: the policy, the tone tiers and one reminder candidate."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from thokdesk.domain import Language


class ReminderTier(StrEnum):
    """How the desk follows up an overdue balance, chosen from the oldest overdue invoice."""

    GENTLE = "gentle"  # 1 to 7 days past due: a polite nudge to the shop
    FIRM = "firm"  # 8 to 30 days past due: a clear request to the shop
    OWNER_CALL = "owner_call"  # more than 30 days: the owner calls; nothing goes to the shop


class SkipReason(StrEnum):
    """Why a candidate is not followed up now. Any one of them stops the reminder."""

    KILL_SWITCH_ON = "kill_switch_on"
    BLOCKED_SHOP = "blocked_shop"
    UNKNOWN_SHOP = "unknown_shop"
    PAYMENT_CLAIM_PENDING = "payment_claim_pending"
    COOLDOWN = "cooldown"
    NOTHING_OVERDUE = "nothing_overdue"


class ReminderPolicy(BaseModel):
    """Owner-set limits for payment follow-ups.

    ``gentle_max_days`` and ``firm_max_days`` are the upper ends of the first two tiers: with the
    defaults 1-7 days overdue is gentle, 8-30 firm, and anything older an owner call.
    ``cooldown_days`` is the least time between two follow-ups of one shop (a reminder or a call
    task). ``upi_id`` adds a "pay by UPI" line when set; it is never guessed.
    """

    cooldown_days: int = Field(default=3, ge=0)
    gentle_max_days: int = Field(default=7, ge=1)
    firm_max_days: int = Field(default=30, ge=1)
    upi_id: str = ""


class ReminderCandidate(BaseModel):
    """One shop with an overdue balance, the tier it falls in and whether it may be reminded now.

    Every figure is copied from the shop's ``LedgerSummary``; nothing here is estimated.
    """

    customer_id: str
    shop_name: str
    contact_name: str | None = None
    language: Language
    tier: ReminderTier
    overdue_paise: int
    outstanding_paise: int
    overdue_invoices: int
    oldest_due_on: date
    days_overdue: int
    last_followup_at: datetime | None = None
    skip_reasons: list[SkipReason] = Field(default_factory=list)
    why: list[str] = Field(default_factory=list)

    @property
    def eligible(self) -> bool:
        """True when nothing stops the follow-up right now."""
        return not self.skip_reasons

    @property
    def to_shop(self) -> bool:
        """True for the tiers that send the shop a message (gentle and firm)."""
        return self.tier is not ReminderTier.OWNER_CALL
