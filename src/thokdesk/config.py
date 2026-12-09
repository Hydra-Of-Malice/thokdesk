"""Runtime configuration, read from environment variables (and ``.env`` in development)."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-backed settings for one ThokDesk process."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # "fake": deterministic offline stand-ins; "live": SIE Serverless + Sarvam
    thokdesk_provider_mode: Literal["fake", "live"] = "fake"
    thokdesk_data_dir: str = "data/seed"
    thokdesk_kill_switch: bool = False
    # The WhatsApp number is shared with another inbox (a CRM subscribed to the same WABA):
    # stay silent for senders who are not the owner or a registered customer, and do not mark
    # their messages read, so the other system keeps handling them.
    thokdesk_shared_number: bool = False
    # Guest WhatsApp demo: a stranger who sends the join word becomes a temporary synthetic shop,
    # orders through the normal pipeline and approves their own orders (they also play the
    # owner). Off by default. Senders without the join word are unaffected, so a shared number
    # still leaves them to the other inbox.
    guest_demo: bool = False
    guest_join_word: str = "thok"  # matched case-insensitively as a whole word
    # Comma-separated greetings that also start the demo, only as the whole message ("hi").
    guest_greetings: str = ""
    # The demo seller code a WhatsApp demo seller types to see and decide guest orders. It is
    # printed in the demo itself: a demo convenience, not a credential.
    demo_seller_code: str = "1234567890"
    seller_session_hours: int = 2
    guest_credit_limit_paise: int = 1_500_000  # ₹15,000, so a large order shows a credit hold
    guest_ttl_hours: int = 48  # guest shops are removed this long after joining
    guest_max_active: int = 300
    guest_messages_per_hour: int = 40  # per guest number, sliding window
    # The WhatsApp number shown on the website (digits, country code first, no '+')
    whatsapp_display_number: str = ""
    # Answer a voice note with a voice note too: the reply text that passed the gate is spoken
    # by the TTS provider (Sarvam Bulbul) and sent after the text. Meta WhatsApp only.
    voice_replies: bool = False
    # After an approval, send the GST invoice as a PDF document after the confirmation (Meta
    # WhatsApp); on Twilio the confirmation links to the order page instead.
    invoice_pdf_replies: bool = False
    # UPI payment link on the approval confirmation (and a QR on the invoice PDF). Both must be
    # set; empty means no link anywhere. Never put a placeholder VPA here.
    upi_vpa: str = ""
    upi_payee_name: str = ""
    # Enables POST /api/v1/demo/reset (Bearer this token): seed stock back, open orders closed.
    demo_reset_token: str = ""

    # SIE (Superlinked Inference Engine)
    sie_api_key: str = ""
    sie_base_url: str = ""
    sie_model_extractor: str = "Qwen/Qwen3.8-27B-FP8"
    sie_model_embedder: str = "BAAI/bge-m3"
    sie_model_reranker: str = "Qwen/Qwen3-Reranker-4B"
    sie_model_guard: str = "Qwen/Qwen3Guard-Gen-4B"
    sie_model_stt: str = "openai/whisper-large-v3-turbo"
    sie_model_ocr: str = "lightonai/LightOnOCR-2-1B"
    sie_model_pdf: str = "docling"
    # Small zero-shot intent classifier (SIE extract with labels). Empty turns it off.
    sie_model_intent: str = "knowledgator/gliclass-instruct-large-v1.0"
    # Skip the 27B extraction call when the rules and the small classifier agree on an intent
    # that carries no order lines (confirm, greeting, payment claim) at or above this score.
    intent_router: bool = True
    intent_router_threshold: float = 0.75
    # Superlinked PII model that masks names and places in text sent to outside AI tools (the
    # MCP server); phone numbers, UPI ids and emails are always masked by pattern too.
    sie_model_pii: str = "superlinked/pii-redact"

    # Sarvam
    sarvam_api_key: str = ""
    sarvam_stt_model: str = "saaras:v4"
    sarvam_llm_model: str = "sarvam-105b"
    sarvam_tts_model: str = "bulbul:v3"

    whatsapp_provider: Literal["meta", "twilio"] = "meta"

    # WhatsApp Cloud API (Meta)
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_app_id: str = ""
    whatsapp_verify_token: str = "change-me"
    whatsapp_app_secret: str = ""
    whatsapp_graph_version: str = "v23.0"
    whatsapp_owner_template: str = ""
    whatsapp_owner_template_lang: str = "en"
    # Twilio WhatsApp Sandbox
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = ""
    twilio_status_callback_url: str = ""
    public_base_url: str = ""

    owner_wa_id: str = ""

    # Password for /owner and /chat (HTTP Basic, any user name). Required on a public server.
    owner_dashboard_token: str = ""
    # False opens the owner pages, the web chat and the owner API to anyone, with no password.
    # Meant for a public demo on synthetic data: anyone can approve orders and spend model calls.
    owner_login: bool = True
    # Browser origins allowed to call the JSON API (comma-separated), e.g. the frontend's URL
    cors_allow_origins: str = ""
    # Local, git-ignored JSON {customer_id: wa_id} mapping real demo phones onto synthetic shops
    demo_contacts_path: str = "var/demo_contacts.json"
    # Shown on /privacy and /data-deletion (optional)
    privacy_contact_email: str = ""

    # Signing secrets
    button_hmac_secret: str = "change-me-button-secret"
    offer_hmac_secret: str = "change-me-offer-secret"

    # Storage
    database_url: str = "sqlite:///./var/thokdesk.db"
    media_dir: str = "var/media"

    # Billing export (/api/v1/exports): ledger names in the distributor's Tally company.
    # ``{rate}`` in the sales ledger becomes the GST rate, e.g. "Sales GST 18%".
    tally_company: str = ""  # SVCURRENTCOMPANY; empty imports into the company open in Tally
    tally_sales_ledger: str = "Sales GST {rate}%"
    tally_cgst_ledger: str = "CGST"
    tally_sgst_ledger: str = "SGST"
    tally_igst_ledger: str = "IGST"
    tally_round_off_ledger: str = "Round Off"
    tally_party_group: str = "Sundry Debtors"

    # Optional Neo4j purchase graph (empty URI uses the in-memory graph)
    neo4j_uri: str = ""
    neo4j_user: str = ""
    neo4j_password: str = ""
    neo4j_database: str = ""

    # Payment follow-ups for overdue udhaar (thokdesk.followups)
    payment_reminder_cooldown_days: int = 3  # at most one follow-up per shop in this many days
    payment_reminder_upi_id: str = ""  # adds a "pay by UPI" line to reminders when set
    payment_reminders_auto: bool = False  # True: the background sweep follows up once a day

    # Per-call price estimate: JSON object mapping model key (as it appears in stats by_model)
    # to a price in US dollars per call. Example: {"sie:whisper-large-v3-turbo": 0.001}
    # Leave empty to omit cost_per_order from /api/v1/stats.
    model_prices: Annotated[dict[str, float], NoDecode] = Field(default_factory=dict)

    # Matching thresholds (overridden by the fitted calibrator's chosen threshold)
    match_accept_threshold: float = 0.80
    match_ambiguity_margin: float = 0.10
    # Fitted matcher calibrators, one <arm>.json per arm (scripts/fit_calibrator.py)
    calibration_dir: str = "data/calibration"

    @field_validator("model_prices", mode="before")
    @classmethod
    def _parse_model_prices(cls, value: Any) -> Any:
        """Accept a JSON object string; an empty or blank value means no prices."""
        if isinstance(value, str):
            return json.loads(value) if value.strip() else {}
        return value


@lru_cache
def get_settings() -> Settings:
    """Load and cache the process settings."""
    return Settings()
