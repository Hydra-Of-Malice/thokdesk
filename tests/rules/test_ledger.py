"""Ledger summary and the credit-hold rules."""

from __future__ import annotations

import pytest

from tests.rules.factories import TODAY, customer, invoice
from thokdesk.domain import ReasonCode
from thokdesk.rules import RulesPolicy, credit_check, credit_hold_reasons, ledger_summary


def test_no_invoices_means_a_clean_ledger() -> None:
    summary = ledger_summary(customer(), [], TODAY)
    assert summary.outstanding_paise == 0
    assert summary.overdue_paise == 0
    assert summary.oldest_overdue_days == 0
    assert summary.open_invoices == []
    assert summary.as_of == TODAY


def test_summary_counts_only_this_customers_unpaid_invoices() -> None:
    invoices = [
        invoice("I1", 100_000, due_days_ago=30),  # overdue 30 days
        invoice("I2", 200_000, due_days_ago=5, paid=50_000),  # overdue 5 days, part paid
        invoice("I3", 300_000, due_days_ago=-3),  # not yet due
        invoice("I4", 400_000, due_days_ago=60, paid=400_000),  # fully paid: ignored
        invoice("I5", 900_000, due_days_ago=90, customer_id="C999"),  # someone else
    ]
    summary = ledger_summary(customer(), invoices, TODAY)
    assert summary.outstanding_paise == 100_000 + 150_000 + 300_000
    assert summary.overdue_paise == 100_000 + 150_000
    assert summary.oldest_overdue_days == 30
    assert [inv.invoice_id for inv in summary.open_invoices] == ["I1", "I2", "I3"]


def test_invoice_due_today_is_not_overdue() -> None:
    summary = ledger_summary(customer(), [invoice("I1", 1000, due_days_ago=0)], TODAY)
    assert summary.overdue_paise == 0
    assert summary.oldest_overdue_days == 0


def test_limit_rule_fires_only_when_outstanding_plus_order_exceeds_limit() -> None:
    cust = customer(credit_limit_paise=1_000_000)
    ledger = ledger_summary(cust, [invoice("I1", 600_000, due_days_ago=-2)], TODAY)
    policy = RulesPolicy()
    assert credit_hold_reasons(cust, ledger, 400_000, policy) == []  # exactly at the limit
    assert credit_hold_reasons(cust, ledger, 400_001, policy) == [ReasonCode.CREDIT_LIMIT_EXCEEDED]


@pytest.mark.parametrize(
    ("due_days_ago", "held"),
    [
        (-10, False),  # not yet due
        (0, False),  # due today
        (5, False),
        (7, False),  # exactly at the grace limit
        (8, True),
        (45, True),
    ],
)
def test_overdue_rule_counts_days_past_due_against_the_grace(due_days_ago: int, held: bool) -> None:
    # credit_days is deliberately long: due_on already includes it, so it must not be added
    cust = customer(credit_days=30)
    ledger = ledger_summary(cust, [invoice("I1", 1000, due_days_ago=due_days_ago)], TODAY)
    expected = [ReasonCode.OVERDUE_INVOICE] if held else []
    assert credit_hold_reasons(cust, ledger, 0, RulesPolicy()) == expected


def test_overdue_grace_comes_from_the_policy() -> None:
    ledger = ledger_summary(customer(), [invoice("I1", 1000, due_days_ago=3)], TODAY)
    assert credit_hold_reasons(customer(), ledger, 0, RulesPolicy(overdue_grace_days=2)) == [
        ReasonCode.OVERDUE_INVOICE
    ]
    assert credit_hold_reasons(customer(), ledger, 0, RulesPolicy(overdue_grace_days=3)) == []


def test_credit_check_reports_the_figures_and_the_reasons() -> None:
    cust = customer(credit_limit_paise=1_000_000)
    ledger = ledger_summary(cust, [invoice("I1", 600_000, due_days_ago=-2)], TODAY)
    fits = credit_check(cust, ledger, 400_000, RulesPolicy())
    assert fits.passed
    assert fits.reasons == [] and fits.explanation == []
    assert (fits.outstanding_paise, fits.exposure_paise) == (600_000, 1_000_000)
    assert fits.credit_limit_paise == 1_000_000
    assert fits.as_of == TODAY

    over = credit_check(cust, ledger, 400_001, RulesPolicy())
    assert not over.passed
    assert over.reasons == credit_hold_reasons(cust, ledger, 400_001, RulesPolicy())
    assert over.exposure_paise == 1_000_001
    (line,) = over.explanation
    assert line.startswith("Credit limit exceeded: outstanding ₹6,000")


def test_credit_check_explains_an_overdue_shop() -> None:
    cust = customer(credit_limit_paise=100_000, credit_days=7)
    ledger = ledger_summary(cust, [invoice("I1", 150_000, due_days_ago=45)], TODAY)
    check = credit_check(cust, ledger, 0, RulesPolicy(overdue_grace_days=10))
    assert check.reasons == [ReasonCode.CREDIT_LIMIT_EXCEEDED, ReasonCode.OVERDUE_INVOICE]
    assert check.oldest_overdue_days == 45
    assert check.overdue_paise == 150_000
    assert check.overdue_grace_days == 10
    assert check.explanation[1].startswith("Overdue: the oldest unpaid invoice is 45 days")


def test_both_credit_rules_can_fire_together() -> None:
    cust = customer(credit_limit_paise=100_000, credit_days=7)
    ledger = ledger_summary(cust, [invoice("I1", 150_000, due_days_ago=45)], TODAY)
    assert credit_hold_reasons(cust, ledger, 0, RulesPolicy()) == [
        ReasonCode.CREDIT_LIMIT_EXCEEDED,
        ReasonCode.OVERDUE_INVOICE,
    ]
