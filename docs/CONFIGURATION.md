# Configuration

Copy [`.env.example`](../.env.example) to `.env` in the repository root. The defaults below come from [`Settings`](../src/thokdesk/config.py). The example environment runs offline with synthetic data, SQLite and fake model providers. Use [Setup](setup.md) for production values and transport onboarding.

## Service and storage

| Setting | Default | What it controls |
| --- | --- | --- |
| `THOKDESK_PROVIDER_MODE` | `fake` | Use `live` to call SIE Serverless and Sarvam. |
| `THOKDESK_DATA_DIR` | `data/seed` | Seed catalogue, shops, pricing and ledger directory. |
| `DATABASE_URL` | `sqlite:///./var/thokdesk.db` | Order, invoice, stock and audit storage. Render supplies a PostgreSQL URL. |
| `MEDIA_DIR` | `var/media` | Location for demo uploads and media files. |
| `DEMO_CONTACTS_PATH` | `var/demo_contacts.json` | Local mapping of demo recipients to synthetic shops. |
| `OWNER_DASHBOARD_TOKEN` | Empty | Password for the server views and Bearer token for owner API calls. Set it for a live service. |
| `OWNER_LOGIN` | `true` | Controls owner authentication. Turning it off opens owner actions for a public synthetic demo. |
| `CORS_ALLOW_ORIGINS` | Empty | Comma-separated browser origins allowed to call the API. |
| `BUTTON_HMAC_SECRET`, `OFFER_HMAC_SECRET` | Local example values | Separate signing keys for interactive buttons and price offers. Replace both before deploying. |
| `THOKDESK_KILL_SWITCH` | `false` | Blocks outgoing replies to customers when enabled. |
| `THOKDESK_SHARED_NUMBER` | `false` | When enabled, the desk leaves unknown senders to the other inbox sharing the WhatsApp number. |
| `GUEST_DEMO` | `false` | Lets a WhatsApp sender who texts the join word try the desk as a temporary synthetic shop and approve their own orders. Senders without the join word are unaffected. |
| `GUEST_JOIN_WORD` | `thok` | Word that starts a guest demo, matched case-insensitively as a whole word. |
| `GUEST_GREETINGS` | empty | Comma-separated greetings (`hi,hello`) that also start a guest demo, only when they are the whole message. The first is what the website asks visitors to send. On a number shared with another inbox, its customers' greetings start the demo too. |
| `GUEST_CREDIT_LIMIT_PAISE` | `1500000` | Credit limit of each guest shop (₹15,000), so a large order shows a credit hold. |
| `GUEST_TTL_HOURS` | `48` | Hours after joining when a guest shop's number is removed. `STOP` removes it at once. |
| `GUEST_MAX_ACTIVE` | `300` | Most guest shops at one time; later joiners are pointed to the web demo. |
| `GUEST_MESSAGES_PER_HOUR` | `40` | Messages one guest number may send in an hour. |
| `WHATSAPP_DISPLAY_NUMBER` | Empty | WhatsApp number shown on the website (digits, country code first). The landing page offers the guest demo only when this and `GUEST_DEMO` are set. |
| `VOICE_REPLIES` | `false` | Answers a WhatsApp voice note with a voice note as well: the reply text that passed the gate is spoken by the TTS provider. Meta WhatsApp only. |
| `DEMO_RESET_TOKEN` | Empty | Enables `POST /api/v1/demo/reset`, called with this value as a Bearer token. It restores seed stock and expires or cancels open orders; booked orders, invoices and the audit log stay. Empty means the route answers 404. |
| `INVOICE_PDF_REPLIES` | `false` | After the owner approves, sends the stored GST invoice as a PDF after the confirmation on Meta WhatsApp. On Twilio the confirmation links to the order page instead. |
| `UPI_VPA`, `UPI_PAYEE_NAME` | Empty | When both are set, the approval confirmation gains a `upi://pay` link for the stored invoice balance (and the invoice PDF a QR of it). Leave empty to add nothing. Payment reminders keep using `PAYMENT_REMINDER_UPI_ID`. |
| `THOKDESK_LOG_FORMAT` | `text` | CLI log format. Use `json` for structured request logs. |
| `PRIVACY_CONTACT_EMAIL` | Empty | Contact shown on the privacy and data deletion pages. |

## Model providers

| Setting | Default | What it controls |
| --- | --- | --- |
| `SIE_API_KEY`, `SARVAM_API_KEY` | Empty | Credentials for the live inference services. |
| `SIE_BASE_URL` | Empty | Override the SIE Serverless endpoint for self-hosting. |
| `SIE_MODEL_EXTRACTOR` | `Qwen/Qwen3.8-27B-FP8` | Structured intent and text span extraction. |
| `SIE_MODEL_EMBEDDER`, `SIE_MODEL_RERANKER` | `BAAI/bge-m3`, `Qwen/Qwen3-Reranker-4B` | Retrieve and score catalogue candidates. |
| `SIE_MODEL_GUARD` | `Qwen/Qwen3Guard-Gen-4B` | Classify outgoing replies. |
| `SIE_MODEL_STT`, `SIE_MODEL_OCR`, `SIE_MODEL_PDF` | `openai/whisper-large-v3-turbo`, `lightonai/LightOnOCR-2-1B`, `docling` | Cross-check voice notes and read images and PDFs. |
| `SIE_MODEL_INTENT` | `knowledgator/gliclass-instruct-large-v1.0` | Zero-shot intent classifier for short replies. Empty turns it off. |
| `INTENT_ROUTER`, `INTENT_ROUTER_THRESHOLD` | `true`, `0.75` | Skip the extraction model when the rules and the classifier (at or above the threshold) agree on a confirmation or greeting with no order lines. Payment claims are routed on the rules alone. |
| `SIE_MODEL_PII` | `superlinked/pii-redact` | Masks names and places in MCP tool results. The MCP server reads `SIE_API_KEY`, `SIE_MODEL_PII` and `MCP_REDACT` (default on) from its own environment. |
| `SARVAM_STT_MODEL`, `SARVAM_LLM_MODEL`, `SARVAM_TTS_MODEL` | `saaras:v4`, `sarvam-105b`, `bulbul:v3` | Primary transcription, optional reply polishing and voice replies. |
| `MATCH_ACCEPT_THRESHOLD`, `MATCH_AMBIGUITY_MARGIN` | `0.80`, `0.10` | Matching defaults. A fitted calibrator can supply the acceptance threshold. |
| `CALIBRATION_DIR` | `data/calibration` | Directory for fitted matcher artifacts. |

## WhatsApp

| Setting | Default | What it controls |
| --- | --- | --- |
| `WHATSAPP_PROVIDER` | `meta` | Use `twilio` for the Twilio WhatsApp Sandbox. |
| `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` | Empty | Credentials and sender identity for Meta outbound messages. |
| `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_APP_ID` | Empty | Meta business account and app identifiers for subscription and health checks. |
| `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` | Empty, local example value | Validate Meta webhook signatures and subscription verification. |
| `WHATSAPP_GRAPH_VERSION` | `v23.0` | Graph API version selected by the app. |
| `WHATSAPP_OWNER_TEMPLATE`, `WHATSAPP_OWNER_TEMPLATE_LANG` | Empty, `en` | Approved Meta template used to alert the owner after the approval window closes. |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM` | Empty | Twilio account, signing credential and sandbox sender. |
| `TWILIO_STATUS_CALLBACK_URL`, `PUBLIC_BASE_URL` | Empty | Delivery-status callback and public webhook origin when behind a proxy. |
| `OWNER_WA_ID` | Empty | WhatsApp recipient for owner approvals. |

## Optional services and frontend

| Setting | Default | What it controls |
| --- | --- | --- |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` | Empty | Optional persistent purchase graph. An empty URI uses memory. |
| `PAYMENT_REMINDER_COOLDOWN_DAYS` | `3` | Minimum days between follow-ups to a shop. |
| `PAYMENT_REMINDER_UPI_ID`, `PAYMENT_REMINDERS_AUTO` | Empty, `false` | Optional UPI instruction and automatic daily follow-up sweep. |
| `TALLY_COMPANY`, `TALLY_PARTY_GROUP` | Empty, `Sundry Debtors` | Tally company and group for imported invoices. |
| `TALLY_SALES_LEDGER` | `Sales GST {rate}%` | Tally sales ledger naming pattern. |
| `TALLY_CGST_LEDGER`, `TALLY_SGST_LEDGER`, `TALLY_IGST_LEDGER`, `TALLY_ROUND_OFF_LEDGER` | `CGST`, `SGST`, `IGST`, `Round Off` | Tally tax and rounding ledger names. |
| `VITE_PROXY_TARGET` | `http://localhost:8000` | Backend target for the [Vite dev server](../web/vite.config.ts). |
| `VITE_API_BASE`, `VITE_EVENTS_BASE` | Same origin, then API origin | Build-time origins for [the frontend API client](../web/src/lib/api.ts) and its event stream. |

Keep live keys and contact mappings in the deployment environment or git-ignored local files. The [Render Blueprint](../render.yaml) records deployment-specific overrides.
