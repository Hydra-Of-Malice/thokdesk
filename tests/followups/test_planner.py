"""The reminder planner and renderer on hand-built ledgers (no app, no store)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from tests.replies import builders
from thokdesk.domain import Customer, Invoice, Language, LedgerSummary, SenderTier
from thokdesk.followups import (
    ReminderCandidate,
    ReminderPolicy,
    ReminderTier,
    SkipReason,
    plan_reminders,
    reminder_allowances,
    render_reminder,
    tier_for,
)
from thokdesk.replies import CommitmentChecker
from thokdesk.rules import ledger_summary

TODAY = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)
POLICY = ReminderPolicy()


def _shop(customer_id: str, **fields: object) -> Customer:
    values: dict[str, object] = {
        "customer_id": customer_id,
        "shop_name": f"Shop {customer_id}",
        "contact_name": "Sharma ji",
        "wa_id": f"91999000{customer_id[-2:]}",
        "area": "Chandni Chowk",
        "price_list_id": "PL-RETAIL",
        "credit_limit_paise": 5_000_000,
        "credit_days": 14,
    }
    values.update(fields)
    return Customer.model_validate(values)


def _ledger(shop: Customer, *late: tuple[int, int]) -> LedgerSummary:
    """A ledger with one invoice per ``(days_late, amount)``; negative days are not yet due."""
    invoices = [
        Invoice(
            invoice_id=f"{shop.customer_id}-{i}",
            customer_id=shop.customer_id,
            issued_on=TODAY - timedelta(days=days + 14),
            due_on=TODAY - timedelta(days=days),
            amount_paise=amount,
        )
        for i, (days, amount) in enumerate(late)
    ]
    return ledger_summary(shop, invoices, TODAY)


def _plan(
    shops: list[Customer],
    ledgers: list[LedgerSummary],
    *,
    last_followup: dict[str, datetime] | None = None,
    pending_claims: tuple[str, ...] = (),
    kill_switch: bool = False,
) -> dict[str, ReminderCandidate]:
    found = plan_reminders(
        shops,
        {lg.customer_id: lg for lg in ledgers},
        policy=POLICY,
        now=NOW,
        last_followup=last_followup,
        pending_claims=pending_claims,
        kill_switch=kill_switch,
    )
    return {c.customer_id: c for c in found}


@pytest.mark.parametrize(
    ("days", "tier"),
    [
        (1, ReminderTier.GENTLE),
        (7, ReminderTier.GENTLE),
        (8, ReminderTier.FIRM),
        (30, ReminderTier.FIRM),
        (31, ReminderTier.OWNER_CALL),
    ],
)
def test_tier_boundaries(days: int, tier: ReminderTier) -> None:
    assert tier_for(days, POLICY) is tier


def test_only_overdue_shops_are_candidates_with_ledger_figures() -> None:
    late, early = _shop("C01"), _shop("C02")
    ledger = _ledger(late, (10, 300_000), (3, 200_000), (-5, 999_900))
    found = _plan([late, early], [ledger, _ledger(early, (-2, 100_000))])
    assert list(found) == ["C01"]
    candidate = found["C01"]
    assert candidate.overdue_paise == 500_000
    assert candidate.outstanding_paise == 1_499_900
    assert candidate.overdue_invoices == 2
    assert candidate.days_overdue == 10
    assert candidate.oldest_due_on == TODAY - timedelta(days=10)
    assert candidate.tier is ReminderTier.FIRM and candidate.eligible
    assert candidate.why[0].startswith("₹5,000 overdue on 2 bills")


def test_skip_reasons() -> None:
    shops = [
        _shop("C01"),
        _shop("C02", sender_tier=SenderTier.BLOCKED),
        _shop("C03", sender_tier=SenderTier.UNKNOWN),
        _shop("C04"),
        _shop("C05"),
        _shop("C06"),
    ]
    ledgers = [_ledger(s, (5, 100_000)) for s in shops[:5]] + [_ledger(shops[5], (40, 100_000))]
    last = {"C05": NOW - timedelta(days=2, hours=23), "C01": NOW - timedelta(days=3)}
    found = _plan(shops, ledgers, last_followup=last, pending_claims=("C04",), kill_switch=True)
    assert found["C01"].skip_reasons == [SkipReason.KILL_SWITCH_ON]
    assert SkipReason.BLOCKED_SHOP in found["C02"].skip_reasons
    assert SkipReason.UNKNOWN_SHOP in found["C03"].skip_reasons
    assert SkipReason.PAYMENT_CLAIM_PENDING in found["C04"].skip_reasons
    assert SkipReason.COOLDOWN in found["C05"].skip_reasons
    # The kill switch stops shop messages only; the owner's call list stays open.
    assert found["C06"].tier is ReminderTier.OWNER_CALL and found["C06"].eligible


def test_most_overdue_first() -> None:
    shops = [_shop("C01"), _shop("C02"), _shop("C03")]
    ledgers = [
        _ledger(shops[0], (3, 100_000)),
        _ledger(shops[1], (45, 100_000)),
        _ledger(shops[2], (3, 900_000)),
    ]
    assert list(_plan(shops, ledgers)) == ["C02", "C03", "C01"]


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("days", [2, 12])
def test_rendered_reminder_passes_the_commitment_checker(language: Language, days: int) -> None:
    shop = _shop("C01", preferred_language=language, shop_name="24x7 Kirana")
    ledger = _ledger(shop, (days, 1_234_550), (-3, 400_000))
    candidate = _plan([shop], [ledger])["C01"]
    message = render_reminder(candidate, to=shop.wa_id, upi_id="sharma.traders@okaxis")
    assert message is not None and message.language is language
    assert "₹12,345.50" in message.text and "sharma.traders@okaxis" in message.text
    checker = CommitmentChecker(builders.catalogue())
    allow = reminder_allowances(candidate, ledger, upi_id="sharma.traders@okaxis")
    assert checker.check(message, order=None, offers=[], allowances=allow) == []
    # Without the ledger allowances the same text is refused.
    kinds = {v.kind for v in checker.check(message, order=None, offers=[])}
    assert "unapproved_amount" in kinds


def test_a_figure_that_differs_from_the_ledger_is_refused() -> None:
    shop = _shop("C01")
    ledger = _ledger(shop, (4, 500_000))
    candidate = _plan([shop], [ledger])["C01"]
    wrong = candidate.model_copy(update={"overdue_paise": 450_000})
    message = render_reminder(wrong, to=shop.wa_id)
    assert message is not None
    violations = CommitmentChecker(builders.catalogue()).check(
        message, order=None, offers=[], allowances=reminder_allowances(wrong, ledger)
    )
    assert [v.kind for v in violations] == ["unapproved_amount"]


def test_owner_call_has_no_shop_message() -> None:
    shop = _shop("C01")
    candidate = _plan([shop], [_ledger(shop, (31, 100_000))])["C01"]
    assert candidate.tier is ReminderTier.OWNER_CALL
    assert render_reminder(candidate, to=shop.wa_id) is None


def test_greeting_without_a_contact_name() -> None:
    shop = _shop("C01", contact_name=None, preferred_language=Language.HINGLISH)
    candidate = _plan([shop], [_ledger(shop, (2, 100_000))])["C01"]
    message = render_reminder(candidate, to=shop.wa_id)
    assert message is not None and message.text.startswith("Namaste ji!")
