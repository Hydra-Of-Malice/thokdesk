"""Demo web chat: a WhatsApp-lookalike page that drives the same pipeline (clearly labelled).

``POST /chat/{sender}`` accepts text, a voice note, a photo or a PDF, or a button tap, and
queues it exactly like a webhook message (per-sender order is kept). The page polls
``GET /chat/{sender}/messages`` for replies.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse

from thokdesk.app.guests import GUEST_AREA
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.web import get_runtime, templates
from thokdesk.app.worker import Job
from thokdesk.domain.enums import InputKind, SenderTier
from thokdesk.domain.messages import InboundMessage, MediaRef

router = APIRouter(tags=["webchat"], dependencies=[Depends(require_owner)])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
UNKNOWN_DEMO_SENDER = "919999900000"  # not in the synthetic customer list
_MAX_PERSONAS = 12


def kind_for_upload(mime_type: str, filename: str) -> InputKind | None:
    """Map an uploaded file to an input kind (``None`` if we cannot read it)."""
    if mime_type.startswith("audio/"):
        return InputKind.VOICE
    if mime_type.startswith("image/"):
        return InputKind.IMAGE
    if mime_type == "application/pdf" or filename.lower().endswith(".pdf"):
        return InputKind.PDF
    return None


def personas(runtime: Runtime) -> list[dict[str, str]]:
    """Who the demo user can type as: synthetic shops, an unknown number, and the owner."""
    shops = [
        c
        for c in runtime.world.customers
        if c.sender_tier is SenderTier.KNOWN and c.area != GUEST_AREA
    ]
    people = [
        {"id": c.wa_id, "name": c.shop_name, "note": f"{c.area} · {c.tier.value}"}
        for c in shops[:_MAX_PERSONAS]
    ]
    people.append(
        {"id": UNKNOWN_DEMO_SENDER, "name": "Unknown number", "note": "not a registered shop"}
    )
    people.append(
        {
            "id": runtime.owner_id,
            "name": "Owner (approvals)",
            "note": runtime.world.distributor_name,
        }
    )
    return people


@router.get("/chat", response_class=HTMLResponse)
async def chat_page(request: Request, runtime: RuntimeDep) -> HTMLResponse:
    """The web-chat page."""
    return templates.TemplateResponse(
        request,
        "chat.html",
        {
            "personas": personas(runtime),
            "distributor": runtime.world.distributor_name,
        },
    )


@router.post("/chat/{sender}")
async def post_message(
    sender: str,
    runtime: RuntimeDep,
    text: Annotated[str, Form()] = "",
    button_id: Annotated[str, Form()] = "",
    button_title: Annotated[str, Form()] = "",
    file: Annotated[UploadFile | None, File()] = None,
) -> dict[str, Any]:
    """Queue one web-chat message (text, upload or button tap) for ``sender``."""
    media: MediaRef | None = None
    data: bytes | None = None
    if button_id:
        kind, body = InputKind.BUTTON, button_title or "✓"
    elif file is not None and file.filename:
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="File too large (max 10 MB)")
        mime = file.content_type or "application/octet-stream"
        upload_kind = kind_for_upload(mime, file.filename)
        if upload_kind is None:
            raise HTTPException(status_code=415, detail="Send a voice note, a photo or a PDF")
        kind, body = upload_kind, text or None
        media = MediaRef(
            mime_type=mime, filename=file.filename, sha256=hashlib.sha256(data).hexdigest()
        )
    elif text.strip():
        kind, body = InputKind.TEXT, text.strip()
    else:
        raise HTTPException(status_code=422, detail="Type a message, attach a file or tap a button")
    customer = runtime.world.customer_by_wa_id(sender)
    message = InboundMessage(
        message_id=f"web-{uuid.uuid4().hex}",
        channel="webchat",
        sender_id=sender,
        sender_name=customer.shop_name if customer else None,
        received_at=datetime.now(tz=UTC),
        kind=kind,
        text=body,
        media=media,
        button_payload=button_id or None,
    )
    entry = runtime.webchat.record_inbound(message)
    runtime.worker.submit(Job(key=sender, message=message, media_bytes=data))
    return {"accepted": True, "seq": entry.seq, "message_id": message.message_id}


@router.get("/chat/{sender}/messages")
async def get_messages(sender: str, runtime: RuntimeDep, after: int = 0) -> dict[str, Any]:
    """Transcript entries for ``sender`` newer than ``after``, plus the worker backlog."""
    entries = runtime.webchat.transcript(sender, after=after)
    return {"entries": [e.as_dict() for e in entries], "pending": runtime.worker.pending}
