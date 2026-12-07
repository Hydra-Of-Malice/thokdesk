"""WhatsApp Cloud API webhook: verification handshake and message intake.

Meta expects exactly HTTP 200, fast (median <= 250 ms), so the POST handler only checks the
signature, parses, claims each ``wamid`` in the store (retries are dropped here) and queues the
work. Processing happens in the background worker.
"""

from __future__ import annotations

import hmac
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse

from thokdesk.app.runtime import Runtime
from thokdesk.app.web import get_runtime
from thokdesk.app.worker import Job
from thokdesk.channels.whatsapp import (
    ERR_OUTSIDE_WINDOW,
    delivery_failures,
    delivery_status_counts,
    parse_webhook,
    verify_signature,
)

log = logging.getLogger(__name__)
router = APIRouter(tags=["whatsapp"])


@router.get("/webhook/whatsapp", response_class=PlainTextResponse)
async def verify_webhook(
    request: Request,
    mode: Annotated[str, Query(alias="hub.mode")] = "",
    token: Annotated[str, Query(alias="hub.verify_token")] = "",
    challenge: Annotated[str, Query(alias="hub.challenge")] = "",
) -> PlainTextResponse:
    """Meta's subscription handshake: echo ``hub.challenge`` if the verify token matches."""
    expected = request.app.state.settings.whatsapp_verify_token
    if (
        mode == "subscribe"
        and token
        and expected
        and hmac.compare_digest(token.encode(), expected.encode())
    ):
        return PlainTextResponse(challenge)
    log.warning("webhook verification refused (mode=%r)", mode)
    return PlainTextResponse("forbidden", status_code=403)


@router.post("/webhook/whatsapp")
async def receive_webhook(request: Request, background: BackgroundTasks) -> Response:
    """Check ``X-Hub-Signature-256``, dedupe on the message id, queue, and return 200."""
    settings = request.app.state.settings
    body = await request.body()
    signature = request.headers.get("x-hub-signature-256", "")
    if not verify_signature(body, signature, settings.whatsapp_app_secret):
        log.warning("webhook POST with a bad or missing signature")
        return Response(status_code=403)
    try:
        payload = json.loads(body)
    except ValueError:
        return Response(status_code=400)
    runtime: Runtime = get_runtime(request)
    return await _accept(runtime, payload, background)


async def _accept(
    runtime: Runtime, payload: dict[str, Any], background: BackgroundTasks
) -> Response:
    """Record delivery failures, claim and persist each new message, and hand it to the worker."""
    for failure in delivery_failures(payload):
        await run_in_threadpool(runtime.record_failure, failure)
        outbox = runtime.pipeline.outbox
        if outbox is not None and failure.code == ERR_OUTSIDE_WINDOW:
            background.add_task(outbox.recover_owner_delivery, failure)
    for status, count in delivery_status_counts(payload).items():
        runtime.delivery_statuses[status] += count
    for message in parse_webhook(payload):
        fresh = await run_in_threadpool(runtime.store.enqueue_inbound, message)
        if not fresh:
            log.info("duplicate webhook delivery for %s ignored", message.message_id)
            continue
        runtime.worker.submit(
            Job(key=message.sender_id, message=message, already_claimed=True, durable=True)
        )
    return Response(status_code=200)
