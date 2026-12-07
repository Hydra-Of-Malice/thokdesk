# `thokdesk.followups`

Proactive follow-ups for overdue udhaar. Until now the desk only reacted: an overdue shop heard
about its balance when a new order was held. This module plans who to remind, how firmly, and
in which language, from the ledger alone. No model takes part, and no figure is estimated.

```python
from thokdesk.followups import ReminderPolicy, plan_reminders, reminder_allowances, render_reminder

candidates = plan_reminders(
    world.customers,
    ledgers,  # customer_id -> rules.ledger_summary(...) on the business date
    policy=ReminderPolicy(cooldown_days=3, upi_id="distributor@okaxis"),
    now=now,  # timezone-aware
    last_followup=last,  # customer_id -> time of the latest reminder or call task
    pending_claims={"C014"},  # shops whose "payment kar diya" waits for the owner
    kill_switch=pipeline.kill_switch,
)
for c in candidates:
    if c.eligible and c.to_shop:
        message = render_reminder(c, to=customer.wa_id, upi_id=policy.upi_id)
        gate.release(
            message,
            order=None,
            offers=[],
            allowances=reminder_allowances(c, ledgers[c.customer_id], upi_id=policy.upi_id),
        )
```

## Tiers

The tier comes from the oldest overdue invoice (`LedgerSummary.oldest_overdue_days`).

| Days past due | Tier | What happens |
|---|---|---|
| 1 to 7 | `gentle` | "Samay mile to payment kar dijiye" reminder to the shop |
| 8 to 30 | `firm` | "Kripya jaldi payment kar dijiye" reminder, with the days overdue |
| more than 30 | `owner_call` | Nothing goes to the shop. The owner gets a "call this shop" task |

The limits are `ReminderPolicy.gentle_max_days` and `firm_max_days`.

## Skip reasons

Any one of them stops a follow-up. They are listed in this order on the candidate.

| Reason | When |
|---|---|
| `kill_switch_on` | The kill switch is on. Applies to the shop tiers only; a call task is for the owner |
| `blocked_shop` / `unknown_shop` | The shop's `sender_tier` is not `known` |
| `payment_claim_pending` | The shop says it has paid and the claim waits for the owner |
| `cooldown` | The shop had a reminder or a call task less than `cooldown_days` ago (default 3) |
| `nothing_overdue` | Used by the app when the owner names a shop with nothing overdue |

## Messages

Templates are `reminder.*` keys in `replies/templates/{hi,hi_latn,en}.py`, so the key-space test
covers them. A reminder names the overdue amount, the oldest due date and (firm tier) the days
overdue, all copied from the ledger, plus a UPI line when `upi_id` is set. It never offers
credit, a discount or a new due date. `reminder_allowances` gives the commitment checker exactly
those figures (`Allowances.for_payment_reminder`: the ledger's overdue and outstanding amounts,
the days overdue, the due date's day, the shop and contact names and the UPI id). An amount that
does not match the ledger is refused by the checker.

Example (Hinglish, firm):

> Namaste Khan bhai! Khan General Store ke khaate mein ₹23,100 ka bhugtaan 15 din se baaki hai
> (sabse purana bill 22 Nov ko due tha). Kripya jaldi payment kar dijiye.
> UPI se bhejne ke liye: distributor@okaxis
> Payment kar dein to yahin bata dijiye, hum khaate mein check kar lenge. Dhanyavaad!

## In the app

`app/followups.py` (`PaymentFollowups`) runs the planner on the store's open invoices and sends
through `Pipeline.gate()` and the Outbox. Routes are under `/api/v1/followups/payment-reminders`
(see `app/README.md`). Every attempt is audited as `payment_reminder_sent`,
`payment_reminder_blocked` (with the reasons and any checker violations) or
`payment_reminder_owner_call`; the cooldown is read back from those entries, so it survives a
restart. A held reminder is not replaced by a fallback notice: a proactive message that fails
the gate simply does not go out.

With `PAYMENT_REMINDERS_AUTO=true` the background sweep sends every eligible follow-up once a day
(India time), recorded as `payment_reminder_run`. It is off by default.

A shop's answer is an ordinary inbound message. "payment kar diya" becomes a payment claim
(which pauses further reminders until the owner decides it); anything else gets the usual reply.

## Limitations

- Meta WhatsApp only delivers free-form messages within 24 hours of the shop's last message.
  A reminder outside that window needs an approved message template, which is not wired yet. The
  failed delivery is audited as `delivery_failed` like any other, but the reminder still counts
  as sent for the cooldown.
- The cooldown uses wall-clock time, while days overdue use the business date. On the seeded
  demo (a fixed business date) the tiers do not move from day to day.
- "kal de dunga" is not recorded as a promise to pay; the owner sees it in the chat transcript.
