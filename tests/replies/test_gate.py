"""The outbound gate: kill switch, then commitment checker, then guard (fail closed)."""

from __future__ import annotations

from decimal import Decimal

from tests.replies import builders as b
from thokdesk.domain import Catalogue, Language, Order, OutboundMessage, ReasonCode
from thokdesk.replies import Allowances, CommitmentChecker, OutboundGate, render


def _readback(catalogue: Catalogue, order: Order) -> OutboundMessage:
    [message] = render(b.decision(order), language=Language.HINGLISH, catalogue=catalogue)
    return message


def _with_text(message: OutboundMessage, text: str) -> OutboundMessage:
    return message.model_copy(update={"text": text})


def test_clean_message_is_released_with_guard_verdict(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    guard = b.StubGuard()
    result = OutboundGate(checker, guard).release(
        _readback(catalogue, order), order=order, offers=[]
    )
    assert result.released
    assert result.guard is not None and result.guard.allowed
    assert result.reason_codes == []
    assert "Haan, sahi hai" in guard.seen[0]  # the guard also sees button titles


def test_released_without_guard(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    result = OutboundGate(checker, None).release(
        _readback(catalogue, order), order=order, offers=[]
    )
    assert result.released and result.guard is None


def test_kill_switch_blocks_everything(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    guard = b.StubGuard()
    gate = OutboundGate(checker, guard, kill_switch=True)
    result = gate.release(_readback(catalogue, order), order=order, offers=[])
    assert not result.released
    assert result.reason_codes == [ReasonCode.KILL_SWITCH_ON]
    assert guard.seen == []
    gate.kill_switch = False  # owner switches the bot back on
    assert gate.release(_readback(catalogue, order), order=order, offers=[]).released


def test_commitment_violation_blocks_before_the_guard(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    guard = b.StubGuard()
    message = _with_text(_readback(catalogue, order), "Koi baat nahi, udhaar pe bhej denge.")
    result = OutboundGate(checker, guard).release(message, order=order, offers=[])
    assert not result.released
    assert result.reason_codes == [ReasonCode.COMMITMENT_BLOCKED, ReasonCode.NO_APPROVAL_RECORD]
    assert result.violations[0].kind == "unapproved_promise"
    assert result.message is message  # kept for the audit log; the caller sends nothing
    assert guard.seen == []


def test_invented_amount_blocks_without_no_approval_code(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    message = _with_text(_readback(catalogue, order), "Kul: ₹999")
    result = OutboundGate(checker, None).release(message, order=order, offers=[])
    assert result.reason_codes == [ReasonCode.COMMITMENT_BLOCKED]


def test_guard_block(catalogue: Catalogue, order: Order, checker: CommitmentChecker) -> None:
    guard = b.StubGuard(bad_word="Badlav")
    result = OutboundGate(checker, guard).release(
        _readback(catalogue, order), order=order, offers=[]
    )
    assert not result.released
    assert result.reason_codes == [ReasonCode.GUARD_BLOCKED]
    assert result.guard is not None and result.guard.label == "unsafe"


def test_guard_error_fails_closed(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    result = OutboundGate(checker, b.BrokenGuard()).release(
        _readback(catalogue, order), order=order, offers=[]
    )
    assert not result.released
    assert result.reason_codes == [ReasonCode.GUARD_BLOCKED]
    assert result.guard is not None
    assert (result.guard.allowed, result.guard.label, result.guard.model) == (
        False,
        "error",
        "broken-guard",
    )
    assert "ProviderError" in (result.guard.raw or "")


def test_checker_error_fails_closed(catalogue: Catalogue, order: Order) -> None:
    def explode(_offer: object) -> bool:
        raise RuntimeError("signing key missing")

    checker = CommitmentChecker(catalogue, verify_offer=explode)
    result = OutboundGate(checker, b.StubGuard()).release(
        _readback(catalogue, order), order=order, offers=[b.offer(12600)]
    )
    assert not result.released
    assert result.reason_codes == [ReasonCode.COMMITMENT_BLOCKED]
    assert result.violations[0].kind == "checker_error"


def test_allowances_are_passed_to_the_checker(
    catalogue: Catalogue, order: Order, checker: CommitmentChecker
) -> None:
    message = _with_text(_readback(catalogue, order), "₹18,400 baaki hai")
    gate = OutboundGate(checker, None)
    assert not gate.release(message, order=order, offers=[]).released
    allowances = Allowances(amounts_paise=frozenset({1840000}))
    assert gate.release(message, order=order, offers=[], allowances=allowances).released


def test_fixed_menu_messages_skip_the_guard(
    catalogue: Catalogue, checker: CommitmentChecker
) -> None:
    menu = OutboundMessage(
        to="919812345678", text="Who are you? Reply 1 or 2.", language=Language.ENGLISH, kind="menu"
    )
    gate = OutboundGate(checker, b.StubGuard(bad_word="Who"))
    result = gate.release(
        menu,
        order=None,
        offers=[],
        allowances=Allowances(numbers=frozenset({Decimal(1), Decimal(2)})),
    )
    assert result.released and result.guard is None
    other = menu.model_copy(update={"kind": "info"})
    allowed = Allowances(numbers=frozenset({Decimal(1), Decimal(2)}))
    assert not gate.release(other, order=None, offers=[], allowances=allowed).released


def test_menu_messages_still_face_the_commitment_checker(
    catalogue: Catalogue, checker: CommitmentChecker
) -> None:
    menu = OutboundMessage(
        to="919812345678", text="Pay ₹999 now.", language=Language.ENGLISH, kind="menu"
    )
    result = OutboundGate(checker, b.StubGuard(bad_word="zzz")).release(menu, order=None, offers=[])
    assert not result.released and ReasonCode.COMMITMENT_BLOCKED in result.reason_codes
