"""Payment follow-ups in the running app: plan from the live ledger, gate, send, audit.

``PaymentFollowups`` reads the store's open invoices on the business date, asks
``followups.plan_reminders`` for candidates and acts on the ones the owner picks (or, with
``PAYMENT_REMINDERS_AUTO``, on every eligible one once a day):

* gentle or firm tier: the reminder goes through the customer ``OutboundGate`` (kill switch,
  commitment checker with the ledger amounts allowed, guard), then the Outbox. A held reminder
  is never replaced by a fallback text; it is recorded as blocked.
* owner-call tier: nothing goes to the shop. The owner gets a "call this shop" note and the task
  is listed in the preview until the shop is followed up again.

Every attempt is audited: ``payment_reminder_sent``, ``payment_reminder_blocked`` or
``payment_reminder_owner_call``. The cooldown reads those entries back, so it survives restarts.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from thokdesk.app.pipeline import Pipeline, entry_payload
from thokdesk.config import Settings
from thokdesk.domain import Invoice, LedgerSummary, SenderTier
from thokdesk.followups import (
    ReminderCandidate,
    ReminderPolicy,
    ReminderTier,
    SkipReason,
    plan_reminders,
    reminder_allowances,
    render_reminder,
)
from thokdesk.pricing import format_inr
from thokdesk.replies.formatting import to_ist
from thokdesk.rules import ledger_summary

SENT = "payment_reminder_sent"
BLOCKED = "payment_reminder_blocked"
OWNER_CALL = "payment_reminder_owner_call"
DAILY_RUN = "payment_reminder_run"
HISTORY_EVENTS = (SENT, BLOCKED, OWNER_CALL)


class PaymentFollowups:
    """Plan, preview and send payment follow-ups for one running app."""

    def __init__(self, pipeline: Pipeline, store: Any, settings: Settings) -> None:
        self.pipeline = pipeline
        self.store = store
        self.settings = settings
        self._lock = threading.RLock()
        self._last_daily: date | None = None

    @property
    def policy(self) -> ReminderPolicy:
        """The reminder policy from settings."""
        return ReminderPolicy(
            cooldown_days=max(0, self.settings.payment_reminder_cooldown_days),
            upi_id=self.settings.payment_reminder_upi_id.strip(),
        )

    # ------------------------------------------------------------------ planning

    def plan(self) -> list[tuple[ReminderCandidate, LedgerSummary]]:
        """Candidates with the ledger each was built from, most days overdue first."""
        world = self.pipeline.world
        by_shop: defaultdict[str, list[Invoice]] = defaultdict(list)
        for invoice in self.store.list_invoices(status="open"):
            by_shop[invoice.customer_id].append(invoice)
        ledgers = {
            c.customer_id: ledger_summary(c, by_shop.get(c.customer_id, []), world.today)
            for c in world.customers
        }
        pending = {c.customer_id for c in self.store.list_payment_claims() if c.status == "pending"}
        candidates = plan_reminders(
            world.customers,
            ledgers,
            policy=self.policy,
            now=self.pipeline.now(),
            last_followup=self.last_followups(),
            pending_claims=pending,
            kill_switch=self.pipeline.kill_switch,
        )
        return [(c, ledgers[c.customer_id]) for c in candidates]

    def last_followups(self) -> dict[str, datetime]:
        """The time of each shop's latest reminder or call task, from the audit log."""
        latest: dict[str, datetime] = {}
        for entry in self.store.audit_since(0, limit=None, events=(SENT, OWNER_CALL)):
            payload = entry_payload(entry)
            customer_id, at = payload.get("customer_id"), payload.get("at")
            if isinstance(customer_id, str) and isinstance(at, str):
                latest[customer_id] = datetime.fromisoformat(at)
        return latest

    def preview(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Every candidate with the exact text that would be sent (or the owner's call note),
        and the open call tasks: the latest task per shop that is still in the owner-call tier.
        """
        policy = self.policy
        rows = []
        still_due: set[str] = set()
        for candidate, _ledger in self.plan():
            message = render_reminder(candidate, to="", upi_id=policy.upi_id)
            rows.append(
                {
                    "candidate": candidate,
                    "text": message.text if message is not None else None,
                    "call_note": call_note(candidate) if not candidate.to_shop else None,
                }
            )
            if candidate.tier is ReminderTier.OWNER_CALL:
                still_due.add(candidate.customer_id)
        tasks: dict[str, dict[str, Any]] = {}
        for entry in self.store.audit_since(0, limit=None, events=(OWNER_CALL,)):
            payload = entry_payload(entry)
            if payload.get("customer_id") in still_due:
                tasks[payload["customer_id"]] = {"seq": entry["seq"], **payload}
        return rows, sorted(tasks.values(), key=lambda t: -int(t["seq"]))

    # ------------------------------------------------------------------ sending

    def send(
        self, customer_ids: Iterable[str] | None = None, *, actor: str
    ) -> list[dict[str, Any]]:
        """Follow up the given shops, or every eligible one when ``customer_ids`` is ``None``.

        A shop that is not eligible is not contacted; the attempt is audited as blocked with its
        reasons. Returns one result per shop: ``sent``, ``call_task`` or ``blocked``.
        """
        with self._lock:
            plan = {c.customer_id: (c, ledger) for c, ledger in self.plan()}
            if customer_ids is None:
                # Kill-switch blocks are still recorded, so the owner sees what was held back.
                targets = [
                    cid
                    for cid, (c, _) in plan.items()
                    if set(c.skip_reasons) <= {SkipReason.KILL_SWITCH_ON}
                ]
            else:
                targets = list(dict.fromkeys(customer_ids))
            return [self._follow_up(cid, plan.get(cid), actor) for cid in targets]

    def _follow_up(
        self,
        customer_id: str,
        planned: tuple[ReminderCandidate, LedgerSummary] | None,
        actor: str,
    ) -> dict[str, Any]:
        if planned is None:
            reasons = [SkipReason.NOTHING_OVERDUE]
            customer = next(
                (c for c in self.pipeline.world.customers if c.customer_id == customer_id), None
            )
            if customer is not None and customer.sender_tier is SenderTier.BLOCKED:
                reasons.insert(0, SkipReason.BLOCKED_SHOP)
            return self._blocked(customer_id, None, [r.value for r in reasons], actor)
        candidate, ledger = planned
        if candidate.skip_reasons:
            return self._blocked(
                customer_id, candidate, [r.value for r in candidate.skip_reasons], actor
            )
        if not candidate.to_shop:
            return self._call_task(candidate, actor)
        return self._remind(candidate, ledger, actor)

    def _remind(
        self, candidate: ReminderCandidate, ledger: LedgerSummary, actor: str
    ) -> dict[str, Any]:
        pipeline = self.pipeline
        customer = pipeline.world.customer(candidate.customer_id)
        upi_id = self.policy.upi_id
        message = render_reminder(candidate, to=customer.wa_id, upi_id=upi_id)
        if message is None:
            raise RuntimeError("gentle and firm reminders always render a message")
        result = pipeline.gate().release(
            message,
            order=None,
            offers=[],
            allowances=reminder_allowances(candidate, ledger, upi_id=upi_id),
        )
        pipeline.record_gated(result, channel=self._shop_channel())
        if not result.released:
            reasons = [code.value for code in result.reason_codes]
            violations = [v.model_dump(mode="json") for v in result.violations]
            return self._blocked(
                candidate.customer_id, candidate, reasons, actor, violations=violations
            )
        payload = {
            **_facts(candidate),
            "at": pipeline.now().isoformat(),
            "actor": actor,
            "text": message.text,
        }
        pipeline.audit(SENT, payload)
        return {**payload, "status": "sent"}

    def _call_task(self, candidate: ReminderCandidate, actor: str) -> dict[str, Any]:
        note = call_note(candidate)
        payload = {
            **_facts(candidate),
            "at": self.pipeline.now().isoformat(),
            "actor": actor,
            "text": note,
        }
        self.pipeline.audit(OWNER_CALL, payload)
        self.pipeline.owner_note(note, order_id=None, channel=self._shop_channel())
        return {**payload, "status": "call_task"}

    def _blocked(
        self,
        customer_id: str,
        candidate: ReminderCandidate | None,
        reasons: list[str],
        actor: str,
        *,
        violations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            **(_facts(candidate) if candidate else {"customer_id": customer_id}),
            "at": self.pipeline.now().isoformat(),
            "actor": actor,
            "reasons": reasons,
        }
        if violations:
            payload["violations"] = violations
        self.pipeline.audit(BLOCKED, payload)
        return {**payload, "status": "blocked"}

    def _shop_channel(self) -> str:
        outbox = self.pipeline.outbox
        return "whatsapp" if outbox is not None and outbox.whatsapp_enabled else "webchat"

    # ------------------------------------------------------------------ history and schedule

    def history(self, *, customer_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """Audited follow-ups, newest first."""
        rows = []
        for entry in reversed(self.store.audit_since(0, limit=None, events=HISTORY_EVENTS)):
            payload = entry_payload(entry)
            if customer_id is not None and payload.get("customer_id") != customer_id:
                continue
            rows.append({"seq": entry["seq"], "event": entry["event"], **payload})
            if len(rows) >= limit:
                break
        return rows

    def run_daily(self) -> dict[str, int] | None:
        """Send every eligible follow-up once per day (India time). Returns the counts, or
        ``None`` if today's run already happened (also across restarts, via the audit log)."""
        with self._lock:
            today = to_ist(self.pipeline.now()).date()
            if self._last_daily == today:
                return None
            latest = self.store.audit_latest(DAILY_RUN, limit=1)
            if latest and entry_payload(latest[0]).get("day") == today.isoformat():
                self._last_daily = today
                return None
            results = self.send(None, actor="schedule")
            counts = {
                status: sum(r["status"] == status for r in results)
                for status in ("sent", "call_task", "blocked")
            }
            self.pipeline.audit(DAILY_RUN, {"day": today.isoformat(), **counts})
            self._last_daily = today
            return counts


def call_note(candidate: ReminderCandidate) -> str:
    """The owner's "call this shop" note: ledger figures only, never the shop's phone number."""
    who = f" ({candidate.contact_name})" if candidate.contact_name else ""
    return (
        f"Call {candidate.shop_name}{who}: {format_inr(candidate.overdue_paise)} is "
        f"{candidate.days_overdue} days overdue (oldest bill due "
        f"{candidate.oldest_due_on.isoformat()}). No reminder was sent to the shop."
    )


def _facts(candidate: ReminderCandidate) -> dict[str, Any]:
    return {
        "customer_id": candidate.customer_id,
        "shop_name": candidate.shop_name,
        "tier": candidate.tier.value,
        "language": candidate.language.value,
        "overdue_paise": candidate.overdue_paise,
        "outstanding_paise": candidate.outstanding_paise,
        "days_overdue": candidate.days_overdue,
        "oldest_due_on": candidate.oldest_due_on.isoformat(),
    }
