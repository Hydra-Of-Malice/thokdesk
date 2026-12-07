# Module contracts

This file is the single source of truth for each module's public API. Modules are built in parallel against these signatures, so **do not change a signature without updating this file**. Every module is allowed to import:
- `thokdesk.domain`
- `thokdesk.providers.base`
- `thokdesk.config`
- the public API of other modules, as listed here.

General rules:

- Money is integer paise. Quantities resolve to integer pieces.
- **Language models never choose a SKU id, a quantity or a price.** They propose text spans and phrase replies; deterministic code decides the numbers.
- Pure functions where possible. No module reads environment variables directly except `thokdesk.config`.
- Every public function and class has a docstring. Every module has tests under `tests/<module>/`.
- No network calls in tests. Use `thokdesk.providers.fakes`. Tests that hit real APIs are marked `@pytest.mark.live` and skipped by default.

```
inbound message
  → channels (parse webhook, dedupe)
  → intake (voice/photo/pdf → text)
  → extraction (intent + line spans)
  → parsing (quantities)
  → matching (SKU + confidence)
  → pricing (quote / negotiate)
  → rules (credit, stock, MOQ/MOV → decision)
  → replies (render + commitment check + guard)
  → channels (send)
  → orders (state machine, store, audit log)
```

## `thokdesk.parsing`: deterministic Hinglish/Hindi text handling (pure Python)

```python
def detect_script(text: str) -> Script
def detect_language(text: str) -> Language          # HINDI if mostly Devanagari, ENGLISH if no Hindi cues, else HINGLISH
def normalize(text: str) -> str                      # NFC, lowercase Latin, unify digits (Devanagari ०-९ → 0-9), ₹/rs/rupay, collapse spaces, strip emoji
def parse_quantities(text: str) -> list[QuantityMention]
def parse_number_word(token: str) -> Decimal | None  # "dhai"→2.5, "pachees"→25, "साढ़े तीन"→3.5 (multi-token via parse_quantities)
def normalize_unit(token: str) -> UnitKind | None    # "peti"/"पेटी"/"carton"/"ctn"→CASE, "dabba"→INNER, "ladi"→STRIP, "darjan"→DOZEN, "katta"/"bori"→BAG ...
def split_order_lines(text: str) -> list[str]        # split on newlines, commas, " aur ", " और ", "+", numbered bullets
def rule_extract(text: str) -> ExtractionResult      # deterministic baseline extractor: intent + OrderLineDraft per line (source="rules")
def detect_intent(text: str) -> Intent               # keyword rules: price asks ("lagao", "rate kam", "₹116 me"), payment claims, cancel, confirm, greeting
def phonetic_key(text: str) -> str                   # Roman Hinglish sound-alike key: "Parle-G" == "parle ji" == "prl g"; punctuation splits words, "ch" kept
def devanagari_key(text: str) -> str                 # Devanagari twin: consonant skeleton, श/ष→स, ण→न ("बिस्कुट" == "बिसकुट")
def resolve_quantity(text: str) -> QuantityMention | None   # the single ordered quantity in a short span (used to re-read LLM spans)
def parse_price_paise(text: str) -> int | None       # one rupee amount in a span, as paise
```

`QuantityMention.start`/`end` index into `normalize(text)`, not the raw text.

Must handle:
- Fractions: dedh 1.5, dhai/dhaai 2.5, sawa X → X+0.25, paune X → X−0.25, saade X → X+0.5, aadha 0.5, paav 0.25.
- Hindi numbers 0–100 in Roman and Devanagari, including irregular 11–99 (gyarah, barah, pachees, pachaas, sattar, assi, nabbe …) plus sau/hazaar.
- "₹5 wala", "5 wala", "10 rupay wala", "12 wala box" (price point or pack count). Ambiguity is preserved, not guessed.
- Numerals glued to units ("2peti", "5kg").

## `thokdesk.pricing`: deterministic price engine and negotiation (pure Python)

```python
class PriceEngine:
    def __init__(self, price_book: PriceBook, catalogue: Catalogue, *, offer_secret: bytes, now: Callable[[], datetime] = ...)
    def quote_line(self, customer: Customer, sku_id: str, unit: UnitKind, qty: int) -> LineQuote
        # Priority: valid customer override > best applicable slab > list price.
        # Lines below the SKU's MOQ get the list price with BELOW_MOQ_STANDARD_RATE.
        # Never exceed MRP (pieces × MRP). Adds next_slab hint.
    def check_mov(self, customer: Customer, subtotal_paise: int) -> list[ReasonCode]   # [BELOW_MOV] or []
    def evaluate_ask(self, ask: PriceAsk, customer: Customer) -> NegotiationOutcome
        # Bands: AUTO ≥ reference; AGENT within policy.agent_band_bp below reference (counter at the band edge with a condition);
        # OWNER between floor and agent band (needs_owner, recommendation); REJECT below floor or above MRP (counter at reference).
        # An ask on a quantity below the SKU's MOQ is REJECTed (BELOW_MOQ_STANDARD_RATE), counter at the reference.
        # Respects max_negotiation_rounds. The floor never appears in any returned text field.
    def owner_approve(self, outcome: NegotiationOutcome, approved_price_paise: int, *, override_floor: bool = False) -> Offer
        # issued_by="owner", signed; raises FloorViolationError below the floor unless override_floor (audit it)
    def sign_offer(self, offer: Offer) -> Offer
    def verify_offer(self, offer: Offer) -> bool        # signature, same price-list version, not expired
    def is_expired(self, offer: Offer) -> bool
    def mrp_cap_paise(self, sku_id: str, unit: UnitKind) -> int
def apply_offer(order: Order, offer: Offer) -> Order | None
    # reprices lines with the same sku and unit, qty ≥ min_qty and the offer not above the quote (basis NEGOTIATED);
    # None if the offer is for another customer or covers no line
def offer_applied(order: Order, offer: Offer) -> bool
def format_inr(paise: int) -> str                         # the one formatter: 12650 → "₹126.50", 12650000 → "₹1,26,500"
class PricingError(Exception); class FloorViolationError(PricingError)
```

## `thokdesk.matching`: catalogue matching with calibrated confidence

```python
class CatalogueIndex:
    def __init__(self, catalogue: Catalogue, *, embedder: Embedder | None = None)
        # Alias, fuzzy (rapidfuzz), phonetic (parsing.phonetic_key / devanagari_key), generic Hindi product nouns
        # (namak → salt, tel → oil ...) and, with an embedder,
        # dense indexes over "brand name variant pack_size + aliases" in both scripts.
class Matcher:
    def __init__(self, index: CatalogueIndex, *, reranker: Reranker | None = None,
                 calibrator: Calibrator | None = None, accept_threshold: float = 0.8, ambiguity_margin: float = 0.1)
        # Pass accept_threshold=calibrator.threshold when a fitted calibrator is used.
    def match(self, draft: OrderLineDraft, customer: Customer, history: CustomerHistory) -> MatchResult
        # Buyer item code → shop learned alias → exact alias → candidates (fuzzy + phonetic + dense)
        # → rerank → 15 features (FEATURE_NAMES: incl. history prior, pack-size / price-point / variant agreement,
        #   and `unsaid`: a penalty when a rival's name was said in full but this SKU's extra words were not)
        # → calibrated probability shared across candidates plus "none of these" → MATCHED / AMBIGUOUS / NO_MATCH.
        # UNIT_MISSING when the SKU is clear but the unit is missing and the SKU sells in more than one unit.
        # MatchCandidate.score is the calibrated probability. A lone candidate >= 0.5 that is not accepted carries
        # LOW_MATCH_CONFIDENCE; rules then offers the candidates with share >= RulesPolicy.min_option_share (0.05).
        # A bare trailing number <= ₹50 that is a catalogue price point is read as one ("vim bar 10" -> ₹10).
class Calibrator:                     # logistic model over FEATURE_NAMES, numpy-only
    @classmethod
    def fit_listwise(cls, groups: Sequence[Sequence[Mapping[str, float]]], targets: Sequence[Sequence[float]], *,
                     fixed_weights: Mapping[str, float] | None = None,
                     prior_weights: Mapping[str, float] | None = None) -> Calibrator
        # The same softmax over candidates plus "none" (logit 0) that the matcher uses at inference;
        # damped Newton steps pulled toward prior_weights; fixed_weights are not fitted.
    def fit(self, features: list[dict[str, float]], labels: list[int]) -> Calibrator   # legacy pointwise fit; unused
    def predict_proba(self, features: dict[str, float]) -> float
    threshold: float | None; fixed: tuple[str, ...]; meta: dict[str, object]
    def save(self, path: str | Path) -> None          # weights, threshold, fixed features, meta (arm, split, hashes, models)
    @classmethod
    def load(cls, path: str | Path) -> Calibrator
FIXED_WEIGHTS: Mapping[str, float]    # {"history_ordered": 1.0, "history_share": 1.0}: dev labels cannot leak through history
HAND_SET_WEIGHTS: Mapping[str, float] # the prior, and the fallback when no fitted file exists
def choose_threshold(probs: list[float], labels: list[int], *, max_error_rate: float = 0.02) -> float   # risk control on a dev set

# matching/fitting.py
@dataclass(frozen=True)
class CalibrationCase:
    draft: OrderLineDraft; customer: Customer; history: CustomerHistory
    expected_status: MatchStatus; expected_sku_id: str | None = None; acceptable_sku_ids: tuple[str, ...] = ()
def fit_calibration(matcher: Matcher, cases: Sequence[CalibrationCase], *, max_error_rate: float = 0.0,
                    min_threshold: float = PLAUSIBLE_FLOOR, l2: float = 0.1, ...) -> Calibrator
    # Listwise fit on dev, then the lowest threshold (>= 0.5) with no dev wrong accepts, chosen on the matcher's real output.
def calibrator_path(directory: str | Path, arm: str) -> Path      # <directory>/<arm>.json
def load_calibrator(directory: str | Path, arm: str) -> Calibrator | None   # None (and a warning) if missing
Matcher.rescore(draft: OrderLineDraft, result: MatchResult) -> MatchResult  # re-decide without new model calls
# The app loads <settings.calibration_dir>/default.json (live) or fake.json (offline); scripts/fit_calibrator.py writes them.
```

## `thokdesk.rules`: decisions (pure Python)

```python
class DecisionContext(BaseModel):
    customer: Customer
    ledger: LedgerSummary
    stock: dict[str, StockLevel]
    history: CustomerHistory
    today: date
    owner_credit_override: bool = False   # recorded owner override: credit/overdue reasons become OWNER_CREDIT_OVERRIDE
    readings: dict[str, str] = {}         # both voice transcripts, keyed by intake ALT_* keys, primary first
class Quoter(Protocol):                   # what decide needs from pricing; PriceEngine satisfies it
    def quote_line(self, customer, sku_id, unit, qty) -> LineQuote
    def check_mov(self, customer, subtotal_paise) -> list[ReasonCode]
class RulesPolicy(BaseModel):             # thresholds, e.g. overdue_grace_days = 7
def ledger_summary(customer: Customer, invoices: list[Invoice], today: date) -> LedgerSummary
def credit_hold_reasons(customer: Customer, ledger: LedgerSummary, order_value_paise: int, policy: RulesPolicy) -> list[ReasonCode]
def credit_check(customer: Customer, ledger: LedgerSummary, order_value_paise: int, policy: RulesPolicy) -> CreditCheck
    # credit_hold_reasons plus the figures and explanation lines; used by decide and by Store.approve_order
def resolve_quantities(order: Order, catalogue: Catalogue) -> Order        # qty_in_unit + unit → qty_pieces; UNIT_MISSING / QTY_MISSING
def decide(order: Order, ctx: DecisionContext, engine: Quoter, catalogue: Catalogue, *, policy: RulesPolicy | None = None) -> Decision
    # Per line:
    #   - match not MATCHED → NEEDS_CLARIFICATION + Clarification (options where possible);
    #   - stock: full / part-fill / out of stock;
    #   - quantity anomaly vs history (> 3× max or > 5× median) → ASK, unless CUSTOMER_CONFIRMED;
    #   - price via engine.quote_line.
    # Order level:
    #   - credit: outstanding + this order over the limit, or an invoice more than overdue_grace_days past due → HOLD;
    #   - MOV: below the shop's minimum order value adds BELOW_MOV and a note (standard rate applies);
    #     it does not change the action;
    #   - two voice readings that disagree at message level → one question offering both readings.
    # HOLD codes: CREDIT_LIMIT_EXCEEDED, OVERDUE_INVOICE, UNKNOWN_SENDER, BLOCKED_SENDER.
    # Action precedence: HOLD > ASK > REJECT > PART_FILL > ACCEPT.
    # Fills Decision.explanation with one English line per reason.
```

Clarification option values, applied by `app.clarify.apply_choice`: `sku` = a SKU id; `unit` = a UnitKind; `quantity` = quantity in the line's unit; `asr` = `"line|qty|unit"`; whole-message reading = `"reading:<ALT key>"`; duplicate = `"new"` / `"duplicate"`.

## `thokdesk.orders`: lifecycle, persistence, idempotency

```python
TRANSITIONS: Mapping[OrderStatus, frozenset[OrderStatus]]      # the full table; APPROVED only from AWAITING_OWNER_APPROVAL
AWAITING_CUSTOMER = frozenset({NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION})
def can_transition(src: OrderStatus, dst: OrderStatus) -> bool
def transition(order: Order, dst: OrderStatus, *, reason: ReasonCode | None = None, at: datetime | None = None) -> Order
    # bumps version; raises InvalidTransition; → APPROVED requires reason=OWNER_APPROVED
def status_for_action(action: OrderAction) -> OrderStatus
class Store:                                  # SQLAlchemy; sqlite by default, Postgres via DATABASE_URL
    def __init__(self, database_url: str, *, clock=utc_now, duplicate_window: timedelta = 30 min, max_image_distance: int = 6)
    def create_all(self) -> None
    def claim_message(self, message_id: str) -> bool        # atomic insert; False if already seen (webhook retries)
    def allocate_twilio_reply_numbers(self, sender_id: str, count: int) -> int
    def remember_twilio_options(self, sender_id: str, first_number: int, buttons: Sequence[Button], *,
                                ttl: timedelta) -> None
    def twilio_options(self, sender_id: str) -> dict[str, tuple[Button, datetime]] | None
    def save_order(self, order: Order) -> None               # optimistic version check (StaleOrderVersion); history row per version
    def approve_order(self, order: Order, customer: Customer, catalogue: Catalogue, today: date, *, channel: str,
                      policy: RulesPolicy | None = None, owner_credit_override: bool = False) -> Order
        # rechecks credit in the same transaction; on failure returns the order HELD, uninvoiced
        # ("approval_credit_recheck_failed"); with the override approves ("approval_credit_override_used")
    def dispatch_order(self, order_id: str, *, expected_version: int | None = None) -> Order
    def deliver_order(self, order_id: str, *, expected_version: int | None = None) -> Order
    def initialize_ledger(self, seed: list[Invoice], customers: list[Customer], catalogue: Catalogue, today: date) -> None
    def list_invoices(self, *, customer_id: str | None = None, status: InvoiceStatus | None = None) -> list[TaxInvoice]
    def get_invoice(self, invoice_id: str) -> TaxInvoice | None
    def record_payment(self, customer_id: str, receipt: Receipt) -> Payment
    def list_payments(self, customer_id: str | None = None) -> list[Payment]
    def record_payment_claim(self, customer_id: str, message_id: str, text: str, received_at: datetime) -> bool
    def list_payment_claims(self) -> list[PaymentClaim]
    def confirm_payment_claim(self, claim_id: str, receipt: Receipt) -> PaymentClaim
    def reject_payment_claim(self, claim_id: str, note: str | None = None) -> PaymentClaim
    def get_order(self, order_id: str) -> Order | None
    def order_history(self, order_id: str) -> list[Order]
    def open_orders_for(self, customer_id: str) -> list[Order]
    def list_orders(self, status: OrderStatus | None = None, limit: int | None = 100) -> list[Order]   # None reads all matches
    def expire_stale(self, *, now: datetime | None = None, older_than: timedelta,
                     statuses: Collection[OrderStatus] = AWAITING_CUSTOMER) -> list[str]
        # each in one transaction: → EXPIRED, release stock, "order_expired" audit entry
    def reserve_stock(self, order: Order) -> dict[str, int]  # atomic conditional decrement; filled pieces per sku
    def release_stock(self, order: Order) -> None
    def seed_stock(self, levels: list[StockLevel]) -> None
    def stock_snapshot(self) -> dict[str, StockLevel]
    def append_audit(self, event: str, payload: dict, *, order_id: str | None = None) -> str   # hash-chained; returns entry hash
    def audit_log(self, order_id: str | None = None) -> list[dict]
    def verify_audit_chain(self) -> bool
    def record_fingerprint(self, customer_id: str, fingerprint: str, order_id: str) -> str | None   # earlier order_id if within the window
def content_fingerprint(customer_id: str, lines: list[OrderLineDraft]) -> str
    # order-insensitive hash of normalized product + quantity; a line's asked price is part of its key,
    # so a price ask is not a duplicate of the order it haggles over
def image_fingerprint(image_bytes: bytes) -> str              # perceptual hash (imagehash) for forwarded chits
```

## `thokdesk.providers`: SIE + Sarvam implementations and fakes

```python
# providers/fakes.py: deterministic offline stand-ins for every protocol in providers/base.py
def fake_provider_set(**overrides) -> ProviderSet
    # FakeSpeechToText, FakeImageReader, FakePdfReader, FakeEmbedder, FakeReranker, FakeStructuredLLM,
    # FakeTextLLM, FakeGuard, FakeTransliterator, FakeTextToSpeech, FailingProvider
# providers/sie.py (the only module that imports sie_sdk):
class SieClient    # retries 429/5xx with backoff; at most 4 chat/generate calls in flight per client
    SieSpeechToText, SieImageReader, SiePdfReader, SieEmbedder, SieReranker, SieStructuredLLM, SieTextLLM, SieGuard
def parse_guard_output(raw: str, *, block_controversial: bool = True) -> GuardVerdict   # unparseable → blocked
# providers/sarvam.py (the only module that imports sarvamai):
    SarvamSpeechToText (saaras:v4, codemix, keyterms), SarvamTextLLM (sarvam-105b, reasoning off),
    SarvamStructuredLLM, SarvamTransliterator, SarvamTextToSpeech (bulbul:v3 → OGG/Opus)
ARMS = ("default", "no_sie", "fake")
def build_providers(settings: Settings, *, arm: str = "default") -> ProviderSet
    # "default": Sarvam speech/narration/TTS + SIE for everything else (fakes when THOKDESK_PROVIDER_MODE=fake)
    # "no_sie":  default with embedder=None and reranker=None (matching ablation: fuzzy + phonetic only)
    # "fake":    fake_provider_set(), always offline
def warm_up(providers: ProviderSet) -> dict[str, float]   # one tiny call per slot; latency in ms, NaN if it failed
```

Every failure reaches callers as `ProviderError`, never as an SDK exception.

## `thokdesk.intake`: turn any inbound message into text

```python
def to_text(message: InboundMessage, media_bytes: bytes | None, providers: ProviderSet,
            *, keyterms: list[str] | None = None) -> InputKindSummary
    # Never raises on a provider failure; notes say what fell back.
    # VOICE: primary STT + cross-check STT, both kept in alt_texts. Disagreement on numbers/products is
    #        flagged as ASR_DISAGREEMENT (comparison happens after extraction, see extraction.compare_readings).
    # IMAGE: image_reader (+ caption). PDF: docling and the local pdfplumber text layer are both read;
    #        docling is used unless it failed or merged lines. TEXT: passthrough.
def language_of(text: str, *, default: Language = Language.HINGLISH) -> Language
def is_unreadable(text: str) -> bool
# alt_texts keys (import these, don't hard-code strings):
ALT_PRIMARY = "stt_primary"; ALT_CROSSCHECK = "stt_crosscheck"; ALT_CAPTION = "caption"
ALT_PDF_READER = "pdf_reader"; ALT_PDF_TEXT_LAYER = "pdf_text_layer"
```

## `thokdesk.extraction`: intent and line spans (LLM proposes, code verifies)

```python
def extract(text: str, *, llm: StructuredLLM | None, language: Language) -> ExtractionResult
    # 1. parsing.rule_extract (always).
    # 2. If llm: LLM proposes intent + spans (product_text, quantity_text, buyer_item_code, asked price) via JSON schema.
    # 3. A span must occur in the message or it is dropped. Quantities and asked prices are re-read from the
    #    spans with parsing.resolve_quantity / parse_price_paise; any number the LLM writes is ignored.
    # 4. Merge (source="merged"); where rules and LLM read different numbers the field is left empty with a note.
    # 5. Instruction-like text adds INJECTION_SUSPECTED and freezes the rule intent. CANCEL, PAYMENT_CLAIM and
    #    PRICE_ASK found by the rules can't be overridden. A ProviderError returns the rule result with a note.
def compare_readings(a: ExtractionResult, b: ExtractionResult) -> list[ReasonCode]
    # [ASR_DISAGREEMENT] if line count, quantities or units differ.
def detect_injection(text: str) -> list[str]        # the instruction-like phrases found (pattern-based)
# extraction/prompts.py: SYSTEM_PROMPT, RESPONSE_SCHEMA (no number fields), MAX_LINES, MAX_MESSAGE_CHARS
```

## `thokdesk.replies`: render, check, guard

```python
def render(decision: Decision, *, language: Language, catalogue: Catalogue, to: str | None = None,
           ledger: LedgerSummary | None = None, mov_paise: int | None = None,
           button_signer: ButtonSigner | None = None) -> list[OutboundMessage]     # templates in hi / hi-Latn / en
def render_negotiation(outcome: NegotiationOutcome, *, language: Language, catalogue: Catalogue, to: str) -> OutboundMessage
    # an offer with issued_by="owner" uses the "owner approved this rate" wording
def render_owner_card(decision: Decision, *, catalogue: Catalogue, to: str, customer: Customer | None = None,
                      ledger: LedgerSummary | None = None, button_signer: ButtonSigner | None = None) -> OutboundMessage
def render_fulfilment(order: Order, *, to: str) -> OutboundMessage  # dispatched or delivered
def render_confirmation(order: Order, *, language: Language, catalogue: Catalogue, to: str) -> OutboundMessage
def render_notice(reason: ReasonCode, *, language: Language, to: str, order_id: str | None = None) -> list[OutboundMessage]
def polish(message: OutboundMessage, llm: TextLLM | None, *, catalogue: Catalogue | None = None) -> OutboundMessage
    # optional LLM rephrase; the checker runs AFTER this

class Allowances:      # the figures, phrases, SKUs and promise categories a message may contain
    @classmethod for_decision(decision, *, ledger=None, mov_paise=None) -> Allowances
    @classmethod for_owner_card(decision, *, customer=None, ledger=None) -> Allowances    # includes "confirmation"
    @classmethod for_negotiation(outcome) -> Allowances
    def merged(self, other: Allowances) -> Allowances

class CommitmentChecker:
    def __init__(self, catalogue: Catalogue, *, secret_terms: Sequence[str] = DEFAULT_SECRET_TERMS,
                 verify_offer: Callable[[Offer], bool] | None = None)
        # pass verify_offer=engine.verify_offer; without it no offer is trusted
    def check(self, message: OutboundMessage, *, order: Order | None, offers: list[Offer],
              allowances: Allowances | None = None) -> list[CommitmentViolation]
        # Every ₹ amount, quantity and SKU in the text must appear in the order's quoted values, a verified
        # offer or the allowances. Product names and allowed phrases are masked together, so neither can
        # split the other. Promise phrases ("udhaar pe bhej denge", "discount de denge", "free") need an
        # approval record; negated promises and confirmation questions are not promises. Secret terms
        # (cost, margin, lagat, लागत ...) are always refused.
class OutboundGate:
    def __init__(self, checker: CommitmentChecker, guard: Guard | None, *, kill_switch: bool = False)
    def release(self, message: OutboundMessage, *, order: Order | None, offers: list[Offer],
                allowances: Allowances | None = None) -> GateResult
        # kill switch → commitment checker → guard (fails closed)
```

## `thokdesk.channels`: WhatsApp and web chat

```python
# channels/buttons.py
def sign_button(order_id: str, version: int, action: str, secret: bytes) -> str      # "o:{order_id}:{version}:{action}:{nonce}:{mac}" ≤ 256 chars
def verify_button(payload: str, secret: bytes) -> ButtonAction | None
# channels/whatsapp.py
def verify_signature(body: bytes, signature_header: str, app_secret: str) -> bool     # X-Hub-Signature-256, constant-time
def parse_webhook(payload: dict) -> list[InboundMessage]                              # text, audio, image, document, interactive button_reply
def delivery_failures(payload: dict) -> list[DeliveryFailure]                         # failed-status callbacks (e.g. 131030, 131047)
# channels/whatsapp_client.py
class WhatsAppClient:
    def __init__(self, access_token: str, phone_number_id: str, *, graph_version: str = "v23.0", ...)
    def send(self, message: OutboundMessage) -> str                                    # text or interactive buttons (≤3, titles ≤20)
    def send_template(self, to: str, name: str, language: str, components: Sequence[dict]) -> str
    def send_audio(self, to: str, audio: bytes, *, mime_type: str = "audio/ogg") -> str
    def download_media(self, media_id: str) -> tuple[bytes, str]                       # immediately; URLs expire in 5 minutes
    def mark_read(self, message_id: str, *, typing: bool = False) -> None
    # raises WhatsAppError; OutsideWindowError (24-hour window), RecipientNotAllowedError (test-number list)
# channels/twilio.py
def verify_signature(url: str, params: Iterable[tuple[str, str]], signature: str, auth_token: str) -> bool
def parse_webhook(params: Mapping[str, str]) -> InboundMessage | None
def delivery_failure(params: Mapping[str, str]) -> DeliveryFailure | None
# channels/twilio_client.py
class TwilioClient:
    def send(self, message: OutboundMessage) -> str
    def resolve_reply(self, message: InboundMessage) -> InboundMessage  # number or unambiguous title → button tap
    def download_media(self, media_id: str) -> tuple[bytes, str]
    def mark_read(self, message_id: str, *, typing: bool = False) -> None   # no-op
# channels/webchat.py
class WebChatChannel:                                                                  # in-memory transcript for the demo web chat
    def send(self, message: OutboundMessage) -> str
    def record_inbound(self, message: InboundMessage) -> ChatEntry
    def transcript(self, conversation: str, after: int = 0) -> list[ChatEntry]
```

## `thokdesk.app`: FastAPI app, worker, pipeline, dashboard

```python
def create_app(settings: Settings | None = None) -> FastAPI
def build_runtime(settings: Settings, *, world=None, store=None, providers=None, whatsapp=None) -> Runtime
    # loads the seed world, applies the git-ignored demo contacts, opens the store, builds providers and channels
class Runtime:
    def sweep(self, *, force: bool = False) -> list[str]   # expire stale read-backs; at most once per 5 minutes
class Pipeline:
    def __init__(self, world: World, store: Store, providers: ProviderSet, settings: Settings)
    def handle(self, message: InboundMessage, media_bytes: bytes | None = None) -> list[GateResult]
```

Routes, auth and the request flow are in [`src/thokdesk/app/README.md`](../src/thokdesk/app/README.md). `thokdesk serve`, `thokdesk demo` and `thokdesk warm-up` are in `thokdesk/cli.py`.

## `thokdesk.data`: the synthetic world

```python
def load_world(seed_dir: str | Path) -> World
def generate_world(seed: int = 7) -> World          # deterministic synthetic Delhi distributor
def write_world(world: World, seed_dir: str | Path) -> None
def world_problems(world: World) -> list[str]       # consistency checks (prices, MOQs, stock, aliases)
def load_contact_overrides(path: str | Path) -> dict[str, str]     # {customer_id: wa_id}; missing file → {}
def apply_contact_overrides(world: World, overrides: Mapping[str, str], *, owner_wa_id: str = "") -> World
    # real demo phones from a git-ignored file (Settings.demo_contacts_path); never committed
```

Every id, price, cost and phone number in `data/seed/` is synthetic (`91999990xxxx` numbers).

## `thokdesk.graph`: owner purchase insights

```python
class PurchaseGraph(Protocol):
    def replace(self, snapshot: Snapshot) -> None
    def replace_purchases(self, customer_id: str, purchases: tuple[Purchase, ...]) -> None
    def snapshot(self) -> Snapshot
    def close(self) -> None
class MemoryGraph: ...
class Neo4jGraph: ...
def resync(graph: PurchaseGraph, world: World, store: Store) -> Snapshot
def upsert_approved_order(graph: PurchaseGraph, world: World, store: Store, order: Order) -> None
    # Call after persisting approval. Refreshes the shop's edges with absolute totals from SQL.
```

`graph.insights.Insights` computes lift, peer recommendations, dormant shops and sales shares
from either backend's snapshot. See the [graph module](../src/thokdesk/graph/README.md).

## `thokdesk.eval`: proof numbers

```python
def load_dataset(path: str | Path) -> list[EvalCase]     # MatchingCase | OrderCase | NegotiationCase | GuardCase
def select(cases: Iterable[EvalCase], split: Split | None) -> list[EvalCase]
def run(cases: Sequence[EvalCase], *, arm: str, world: World, systems: Systems | None = None,
        calibration_cases: Sequence[MatchingCase] = (), split: str = "test",
        calibrator_path: str | Path | None = None) -> EvalReport
    # selective accuracy, coverage, AURC, false-order rate with a 95% upper bound,
    # negotiation safety (0 below floor), guard false-block/false-pass by script.
    # With calibrator_path, the saved dev-fitted file the app also uses is installed (refused unless it records a dev fit);
    # otherwise, on the test split, the calibrator and threshold are fitted on calibration_cases (dev) first.
    # A crash on a case is scored as the fail-closed outcome.
def render_markdown(report: EvalReport) -> str
def render_comparison(reports: Sequence[EvalReport]) -> str
def write_report(report: EvalReport, out_dir: str | Path, stem: str) -> tuple[Path, Path]
```

`scripts/run_eval.py --calibrator auto|artifact|refit|prior` picks the calibrator; `auto` uses `data/calibration/<arm>.json` when it records a dev fit on the current matching set, and the report names the calibrator used.

`scripts/run_eval.py` refuses to run if a dataset, its frozen test split or the seed world no longer matches `eval/datasets/MANIFEST.json`.

## `thokdesk.replenishment`: draft purchase orders for the warehouse (extension)

```python
def draft_purchase_order(world: World, demand: Mapping[str, DemandHistory], terms: Mapping[str, SupplierTerms],
                         policy: ReplenishmentPolicy, *, trigger_order: Order | None = None,
                         positions: Mapping[str, StockPosition] | None = None,
                         company_asks: Sequence[CompanyAsk] = (), po_draft_id: str | None = None) -> DraftPurchaseOrder
    # terms must name exactly one supplier. AWAITING_APPROVAL when there are lines, DRAFT when nothing is orderable.
    # A trigger order's unfilled pieces become backorders. Risky lines are held with reasons (en + hi).
def demand_from_orders(orders: Iterable[Order], catalogue: Catalogue, *, histories: Iterable[CustomerHistory] = (),
                       end_on: date | None = None, window_days: int = 56) -> dict[str, DemandHistory]
    # daily requested pieces from APPROVED, DISPATCHED and DELIVERED orders; CustomerHistory fallback, confidence capped at MEDIUM
def check_inbound_invoice(po: DraftPurchaseOrder, invoice_lines: Sequence[InvoiceLine],
                          terms: Mapping[str, SupplierTerms], *, min_shelf_life_fraction: float = 0.6) -> list[RuleFinding]
DraftPurchaseOrder.approve(approved_by: str, *, at=None, note=None) -> DraftPurchaseOrder   # the route to APPROVED
DraftPurchaseOrder.reject(rejected_by: str, *, at=None, note=None) -> DraftPurchaseOrder
    # requires_human_approval: Literal[True]; auto_send_allowed: Literal[False]
def forecast_history(history: DemandHistory, *, method=None) -> DemandForecast   # SES / SBA / TSB chosen by demand pattern
def demand_pattern(pieces) -> PatternStats                                        # ADI 1.32 / CV² 0.49 cut-offs
def abc_classes(values_paise) -> dict[str, AbcClass]                              # 80 / 15 / 5 by value
```

Reason codes live in `replenishment.ReplenishmentReason`, separate from `domain.ReasonCode`.
