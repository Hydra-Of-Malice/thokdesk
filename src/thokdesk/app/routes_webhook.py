"""Signed WhatsApp webhooks for Meta and Twilio with a shared durable inbox."""

from __future__ import annotations

import hmac
import json
import logging
from typing import Annotated, Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse

from thokdesk.app.runtime import Runtime
from thokdesk.app.web import get_runtime
from thokdesk.app.worker import Job
from thokdesk.channels import twilio
from thokdesk.channels.twilio_client import TwilioClient
from thokdesk.channels.whatsapp import (
    ERR_OUTSIDE_WINDOW,
    delivery_failures,
    delivery_status_counts,
    parse_webhook,
    verify_signature,
)
from thokdesk.domain.messages import InboundMessage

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
    if settings.whatsapp_provider != "meta":
        return Response(status_code=403)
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
    number = runtime.settings.whatsapp_phone_number_id
    for failure in delivery_failures(payload, number):
        await run_in_threadpool(runtime.record_failure, failure)
        outbox = runtime.pipeline.outbox
        if outbox is not None and failure.code == ERR_OUTSIDE_WINDOW:
            background.add_task(outbox.recover_owner_delivery, failure)
    for status, count in delivery_status_counts(payload, number).items():
        runtime.delivery_statuses[status] += count
    for message in parse_webhook(payload, number):
        await _enqueue(runtime, message)
    return Response(status_code=200)


@router.post("/webhook/twilio")
async def receive_twilio(request: Request) -> Response:
    """Verify the Twilio inbound form, queue a new message and return empty TwiML."""
    form = await _verified_twilio_form(request)
    if (message := twilio.parse_webhook(form)) is not None:
        runtime = get_runtime(request)
        client = runtime.whatsapp
        if isinstance(client, TwilioClient):
            message = await run_in_threadpool(client.resolve_reply, message)
        await _enqueue(runtime, message)
    return Response("<Response/>", media_type="application/xml")


@router.post("/webhook/twilio/status")
async def receive_twilio_status(request: Request) -> Response:
    """Verify the status callback and surface delivery failures to the owner."""
    form = await _verified_twilio_form(request)
    if (failure := twilio.delivery_failure(form)) is not None:
        await run_in_threadpool(get_runtime(request).record_failure, failure)
    return Response(status_code=200)


async def _verified_twilio_form(request: Request) -> dict[str, str]:
    settings = request.app.state.settings
    signature = request.headers.get("x-twilio-signature", "")
    if settings.whatsapp_provider != "twilio" or not signature or not settings.twilio_auth_token:
        raise HTTPException(status_code=403, detail="Forbidden")
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        raise HTTPException(status_code=415, detail="Expected a form-encoded webhook")
    try:
        fields = parse_qsl(
            (await request.body()).decode(),
            keep_blank_values=True,
            errors="strict",
            max_num_fields=256,
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid webhook form") from None
    url = str(request.url)
    if settings.public_base_url:
        raw_path = request.scope.get("raw_path")
        path = raw_path.decode("ascii") if raw_path else request.url.path
        url = settings.public_base_url.rstrip("/") + path
        if request.url.query:
            url += f"?{request.url.query}"
    if not twilio.verify_signature(url, fields, signature, settings.twilio_auth_token):
        log.warning("Twilio webhook POST with an invalid signature")
        raise HTTPException(status_code=403, detail="Forbidden")
    form = dict(fields)
    if len(form) != len(fields):
        raise HTTPException(status_code=400, detail="Duplicate webhook form field")
    return form


async def _enqueue(runtime: Runtime, message: InboundMessage) -> None:
    if not await run_in_threadpool(runtime.store.enqueue_inbound, message):
        log.info("duplicate webhook delivery for %s ignored", message.message_id)
        return
    runtime.worker.submit(
        Job(key=message.sender_id, message=message, already_claimed=True, durable=True)
    )
