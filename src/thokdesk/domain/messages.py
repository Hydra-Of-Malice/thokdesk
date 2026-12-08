"""Inbound and outbound messages, and the safety gate's verdicts."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from thokdesk.domain.enums import InputKind, Language, ReasonCode


class MediaRef(BaseModel):
    media_id: str | None = None  # WhatsApp media id
    mime_type: str
    local_path: str | None = None  # where the downloaded bytes are stored
    sha256: str | None = None
    filename: str | None = None


class InboundMessage(BaseModel):
    message_id: str  # WhatsApp wamid or a generated id; the idempotency key
    channel: str = "whatsapp"  # "whatsapp" | "webchat" | "test"
    sender_id: str
    sender_name: str | None = None
    received_at: datetime
    kind: InputKind
    text: str | None = None  # text body, caption, or button title
    media: MediaRef | None = None
    button_payload: str | None = None  # signed button id for BUTTON messages
    forwarded: bool = False
    frequently_forwarded: bool = False
    reply_to_message_id: str | None = None


class Button(BaseModel):
    id: str = Field(max_length=256)  # signed payload, see thokdesk.channels.buttons
    title: str = Field(max_length=20)


class OutboundMessage(BaseModel):
    to: str
    text: str
    language: Language
    kind: str  # "readback" | "clarification" | "confirmation" | "hold_notice" |
    #            "negotiation" | "owner_card" | "info" | "refusal"
    buttons: list[Button] = Field(default_factory=list)  # at most 3 on WhatsApp
    order_id: str | None = None
    order_version: int | None = None
    offer_signatures: list[str] = Field(default_factory=list)  # offers whose prices it may quote
    audio_path: str | None = None  # optional voice reply (OGG/Opus)
    document_path: str | None = None  # optional document after the text (the invoice PDF)
    document_name: str | None = None  # file name the recipient sees
    reason_codes: list[ReasonCode] = Field(default_factory=list)


class GuardVerdict(BaseModel):
    allowed: bool
    label: str  # e.g. "safe", "unsafe:pii", "controversial"
    model: str
    latency_ms: float = 0.0
    raw: str | None = None


class CommitmentViolation(BaseModel):
    # "unapproved_amount" | "unapproved_quantity" | "unapproved_promise" | "unapproved_sku"
    # | "secret_leak" | "rude_tone"
    kind: str
    text: str  # the offending fragment
    detail: str


class GateResult(BaseModel):
    """Result of passing an OutboundMessage through the commitment checker and the guard."""

    released: bool
    message: OutboundMessage
    guard: GuardVerdict | None = None
    violations: list[CommitmentViolation] = Field(default_factory=list)
    reason_codes: list[ReasonCode] = Field(default_factory=list)


class InputKindSummary(BaseModel):
    """What the intake step produced from one inbound message (for logs and the dashboard)."""

    kind: InputKind
    text: str  # final text handed to extraction
    language: Language
    provider_notes: list[str] = Field(default_factory=list)
    alt_texts: dict[str, str] = Field(default_factory=dict)  # e.g. {"sie_whisper": "..."}
    reason_codes: list[ReasonCode] = Field(default_factory=list)
