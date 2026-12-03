"""A PO is never APPROVED without an explicit ``approve()`` call, and nothing auto-sends."""

from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from tests.replenishment.factories import make_terms, one_sku_draft, series
from thokdesk.replenishment import DraftPurchaseOrder, POStateError, POStatus


def _po() -> DraftPurchaseOrder:
    return one_sku_draft(make_terms("STEADY", 12, 12_000), series("STEADY", [10] * 56))


def test_draft_is_awaiting_approval_not_approved() -> None:
    po = _po()
    assert po.status is POStatus.AWAITING_APPROVAL
    assert po.decided_by is None


def test_status_cannot_be_assigned() -> None:
    po = _po()
    with pytest.raises(ValidationError):
        po.status = POStatus.APPROVED  # type: ignore[misc]


def test_cannot_construct_approved_without_an_approver() -> None:
    data = _po().model_dump() | {"status": POStatus.APPROVED}
    with pytest.raises(ValidationError, match="decided_by"):
        DraftPurchaseOrder.model_validate(data)


def test_auto_send_can_never_be_switched_on() -> None:
    data = _po().model_dump() | {"auto_send_allowed": True}
    with pytest.raises(ValidationError):
        DraftPurchaseOrder.model_validate(data)


def test_approve_records_who_and_returns_a_new_po() -> None:
    po = _po()
    at = datetime(2026, 12, 18, 11, 30)
    approved = po.approve("Ramesh (warehouse)", at=at, note="theek hai")
    assert approved.status is POStatus.APPROVED
    assert (approved.decided_by, approved.decided_at) == ("Ramesh (warehouse)", at)
    assert approved.auto_send_allowed is False
    assert po.status is POStatus.AWAITING_APPROVAL  # the original is unchanged


def test_approve_needs_a_name() -> None:
    with pytest.raises(ValueError, match="approved_by"):
        _po().approve("  ")


def test_approve_twice_or_after_reject_is_refused() -> None:
    approved = _po().approve("Ramesh")
    with pytest.raises(POStateError):
        approved.approve("Ramesh")
    rejected = _po().reject("Ramesh", note="biscuit hatao")
    assert rejected.status is POStatus.REJECTED
    with pytest.raises(POStateError):
        rejected.approve("Ramesh")
    with pytest.raises(POStateError):
        approved.reject("Ramesh")


def test_empty_draft_cannot_be_approved() -> None:
    po = one_sku_draft(
        make_terms("STEADY", 12, 12_000), series("STEADY", [10] * 56), stock=(999, 0)
    )
    assert po.status is POStatus.DRAFT
    with pytest.raises(POStateError):
        po.approve("Ramesh")
