"""Payment follow-ups: deterministic reminders for overdue udhaar. See ``README.md`` here.

The planner reads each shop's ledger and proposes one follow-up per overdue shop: a gentle or a
firm WhatsApp reminder in the shop's language, or (past 30 days) a "call this shop" task for the
owner. The app sends reminders only through ``replies.OutboundGate``.
"""

from thokdesk.followups.models import ReminderCandidate, ReminderPolicy, ReminderTier, SkipReason
from thokdesk.followups.planner import explain, plan_reminders, tier_for
from thokdesk.followups.render import MESSAGE_KIND, due_text, reminder_allowances, render_reminder

__all__ = [
    "MESSAGE_KIND",
    "ReminderCandidate",
    "ReminderPolicy",
    "ReminderTier",
    "SkipReason",
    "due_text",
    "explain",
    "plan_reminders",
    "reminder_allowances",
    "render_reminder",
    "tier_for",
]
