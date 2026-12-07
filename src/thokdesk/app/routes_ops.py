"""Operations view for the owner: order counts, the durable inbox, the worker and the audit chain.

``GET /ops/metrics`` answers one JSON object that a monitor (or the dashboard) can poll. It needs
the same owner login as the dashboard because it shows per-sender failures.
"""

from __future__ import annotations

import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from thokdesk import __version__
from thokdesk.app.runtime import DELIVERY_FAILURE_EVENT, Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.web import get_runtime

router = APIRouter(tags=["ops"], dependencies=[Depends(require_owner)])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
_STARTED = time.monotonic()


def collect_metrics(runtime: Runtime, *, verify_chain: bool = True) -> dict[str, Any]:
    """Counts and health signals for one running process (blocking; run off the event loop)."""
    store = runtime.store
    orders = store.order_counts()
    return {
        "version": __version__,
        "uptime_s": round(time.monotonic() - _STARTED, 1),
        "mode": runtime.settings.thokdesk_provider_mode,
        "ready": runtime.ready,
        "warmup_error": runtime.warmup_error,
        "kill_switch": runtime.pipeline.kill_switch,
        "whatsapp": runtime.whatsapp is not None,
        "orders": {"total": sum(orders.values()), "by_status": orders},
        "inbox": store.inbox_counts(),
        "inbox_failed": [
            {**row, "updated_at": str(row["updated_at"])} for row in store.failed_inbound()
        ],
        "worker": {"pending": runtime.worker.pending},
        "delivery_failures": len(runtime.failures),
        "delivery_failures_persisted": store.audit_count(DELIVERY_FAILURE_EVENT),
        "delivery_statuses": runtime.delivery_statuses.copy(),
        "audit_chain_ok": store.verify_audit_chain() if verify_chain else None,
    }


@router.get("/ops/metrics")
async def metrics(runtime: RuntimeDep, verify_chain: bool = True) -> dict[str, Any]:
    """Operational counters; ``verify_chain=false`` skips re-hashing the audit log."""
    return await run_in_threadpool(collect_metrics, runtime, verify_chain=verify_chain)
