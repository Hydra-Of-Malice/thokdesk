"""Owner API for payment follow-ups: preview, send and history (``app.followups``)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from thokdesk.app.api_views import money
from thokdesk.app.routes_api import RuntimeDep
from thokdesk.app.security import require_owner
from thokdesk.followups import ReminderCandidate

router = APIRouter(
    prefix="/api/v1/followups", tags=["followups"], dependencies=[Depends(require_owner)]
)
_PATH = "/payment-reminders"


class SendBody(BaseModel, extra="forbid"):
    """Either the shops to follow up, or ``all`` for every eligible shop."""

    customer_ids: (
        Annotated[list[Annotated[str, Field(min_length=1, max_length=64)]], Field(max_length=500)]
        | None
    ) = None
    all: bool = False


def _candidate_view(row: dict[str, Any]) -> dict[str, Any]:
    candidate: ReminderCandidate = row["candidate"]
    return {
        **candidate.model_dump(
            mode="json", exclude={"overdue_paise", "outstanding_paise", "skip_reasons"}
        ),
        "overdue": money(candidate.overdue_paise),
        "outstanding": money(candidate.outstanding_paise),
        "eligible": candidate.eligible,
        "skip_reasons": [reason.value for reason in candidate.skip_reasons],
        "action": "message" if candidate.to_shop else "call",
        "text": row["text"],
        "call_note": row["call_note"],
    }


def _event_view(row: dict[str, Any]) -> dict[str, Any]:
    view = {k: v for k, v in row.items() if k not in ("overdue_paise", "outstanding_paise")}
    view["overdue"] = money(row.get("overdue_paise"))
    view["outstanding"] = money(row.get("outstanding_paise"))
    return view


@router.get(_PATH)
async def preview(runtime: RuntimeDep) -> dict[str, Any]:
    """Overdue shops with the tier, the exact reminder text (or call note) and why."""
    rows, tasks = await run_in_threadpool(runtime.followups.preview)
    policy = runtime.followups.policy
    return {
        "as_of": runtime.world.today.isoformat(),
        "kill_switch": runtime.pipeline.kill_switch,
        "policy": {
            "cooldown_days": policy.cooldown_days,
            "gentle_max_days": policy.gentle_max_days,
            "firm_max_days": policy.firm_max_days,
            "upi_id": policy.upi_id or None,
            "auto": runtime.settings.payment_reminders_auto,
        },
        "items": [_candidate_view(row) for row in rows],
        "call_tasks": [_event_view(task) for task in tasks],
    }


@router.post(f"{_PATH}/send")
async def send(body: SendBody, runtime: RuntimeDep) -> dict[str, Any]:
    """Send reminders to the listed shops, or to every eligible shop with ``all``. Owner-call
    shops get a call task instead; blocked shops are only audited."""
    if body.all == (body.customer_ids is not None):
        raise HTTPException(status_code=422, detail="send either customer_ids or all=true")
    ids = None if body.all else body.customer_ids
    results = await run_in_threadpool(runtime.followups.send, ids, actor="owner-api")
    counts = {
        status: sum(r["status"] == status for r in results)
        for status in ("sent", "call_task", "blocked")
    }
    return {**counts, "results": [_event_view(r) for r in results]}


@router.get(f"{_PATH}/history")
async def history(
    runtime: RuntimeDep,
    customer_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict[str, Any]:
    """Audited follow-ups (sent, blocked, call tasks), newest first."""
    rows = await run_in_threadpool(runtime.followups.history, customer_id=customer_id, limit=limit)
    return {"items": [_event_view(row) for row in rows]}
