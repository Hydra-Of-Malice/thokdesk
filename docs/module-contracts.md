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
def phonetic_key(text: str) -> str                   # Hinglish-aware phonetic key for fuzzy matching (ph/f, v/w, z/j, aa/a, ee/i, oo/u, double letters, trailing 'a')
```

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
        # Respects max_negotiation_rounds. The floor never appears in any returned text field.
    def owner_approve(self, outcome: NegotiationOutcome, approved_price_paise: int) -> Offer   # issued_by="owner", signed
    def sign_offer(self, offer: Offer) -> Offer
    def verify_offer(self, offer: Offer) -> bool
    def mrp_cap_paise(self, sku_id: str, unit: UnitKind) -> int
```

## `thokdesk.matching`: catalogue matching with calibrated confidence

```python
class CatalogueIndex:
    def __init__(self, catalogue: Catalogue, *, embedder: Embedder | None = None)
        # Builds alias, fuzzy (rapidfuzz), phonetic (parsing.phonetic_key) and, if an embedder is given,
        # dense indexes over "brand name variant pack_size + aliases" in both scripts.
class Matcher:
    def __init__(self, index: CatalogueIndex, *, reranker: Reranker | None = None,
                 calibrator: Calibrator | None = None, accept_threshold: float = 0.8, ambiguity_margin: float = 0.1)
    def match(self, draft: OrderLineDraft, customer: Customer, history: CustomerHistory) -> MatchResult
        # Order: buyer item code → shop learned alias → exact alias → candidates (fuzzy + phonetic + dense)
        # → rerank → features (incl. history prior, price-point/pack-size agreement) → calibrated confidence → MATCHED / AMBIGUOUS / NO_MATCH.
        # UNIT_MISSING when the SKU is clear but the unit is missing and the SKU sells in more than one unit.
class Calibrator:                     # logistic regression over match features, numpy-only
    def fit(self, features: list[dict[str, float]], labels: list[int]) -> "Calibrator"
    def predict_proba(self, features: dict[str, float]) -> float
    def save(self, path: str) -> None
    @classmethod
    def load(cls, path: str) -> "Calibrator"
def choose_threshold(probs: list[float], labels: list[int], *, max_error_rate: float = 0.02) -> float   # risk control on a dev set
```

## `thokdesk.rules`: decisions (pure Python)

```python
class DecisionContext(BaseModel):
    customer: Customer
    ledger: LedgerSummary
    stock: dict[str, StockLevel]
    history: CustomerHistory
    today: date
def ledger_summary(customer: Customer, invoices: list[Invoice], today: date) -> LedgerSummary
def resolve_quantities(order: Order, catalogue: Catalogue) -> Order        # qty_in_unit + unit → qty_pieces; UNIT_MISSING / QTY_MISSING
def decide(order: Order, ctx: DecisionContext, engine: PriceEngine, catalogue: Catalogue) -> Decision
    # Per line:
    #   - match not MATCHED → NEEDS_CLARIFICATION + Clarification;
    #   - stock: full / part-fill / out of stock;
    #   - quantity anomaly vs history (> 3× max or > 5× median) → ASK;
    #   - price via engine.quote_line.
    # Order level:
    #   - credit: limit exceeded or overdue > credit_days + grace → HOLD;
    #   - MOV.
    # Action precedence: HOLD (credit) > ASK (any clarification) > PART_FILL > ACCEPT.
    # Fills Decision.explanation with one English line per reason.
```

## `thokdesk.orders`: lifecycle, persistence, idempotency

```python
def can_transition(src: OrderStatus, dst: OrderStatus) -> bool
def transition(order: Order, dst: OrderStatus, *, reason: ReasonCode | None = None) -> Order   # bumps version; raises InvalidTransition
class Store:                                  # SQLAlchemy; sqlite by default, Postgres via DATABASE_URL
    def __init__(self, database_url: str)
    def create_all(self) -> None
    def claim_message(self, message_id: str) -> bool        # atomic insert; False if already seen (webhook retries)
    def save_order(self, order: Order) -> None               # upsert; append-only history row per version
    def get_order(self, order_id: str) -> Order | None
    def open_orders_for(self, customer_id: str) -> list[Order]
    def list_orders(self, status: OrderStatus | None = None, limit: int = 100) -> list[Order]
    def reserve_stock(self, order: Order) -> dict[str, int]  # atomic conditional decrement; returns filled pieces per sku
    def release_stock(self, order: Order) -> None
    def seed_stock(self, levels: list[StockLevel]) -> None
    def stock_snapshot(self) -> dict[str, StockLevel]
    def append_audit(self, event: str, payload: dict, *, order_id: str | None = None) -> str   # hash-chained; returns entry hash
    def audit_log(self, order_id: str | None = None) -> list[dict]
    def verify_audit_chain(self) -> bool
    def record_fingerprint(self, customer_id: str, fingerprint: str, order_id: str) -> str | None   # returns earlier order_id if a near-duplicate within 30 min
def content_fingerprint(customer_id: str, lines: list[OrderLineDraft]) -> str                    # order-insensitive hash of normalized product+qty
def image_fingerprint(image_bytes: bytes) -> str                                                 # perceptual hash (imagehash) for forwarded chits
```

## `thokdesk.providers`: SIE + Sarvam implementations and fakes

```python
# providers/fakes.py: deterministic offline stand-ins for every protocol in providers/base.py
# providers/sie.py:
class SieClient:   # thin wrapper over sie_sdk.SIEClient + the OpenAI-style HTTP endpoints
    SieSpeechToText, SieImageReader, SiePdfReader, SieEmbedder, SieReranker, SieStructuredLLM, SieTextLLM, SieGuard
# providers/sarvam.py:
    SarvamSpeechToText (saaras v4, codemix mode, keyterms), SarvamTextLLM (sarvam-105b),
    SarvamStructuredLLM, SarvamTransliterator, SarvamTextToSpeech (bulbul → OGG/Opus)
def build_providers(settings: Settings, *, arm: str = "default") -> ProviderSet
    # arm: "default" (Sarvam speech/narration + SIE for everything else), "no_sie" (fuzzy-only baseline),
    #      "fake" (all fakes)
def warm_up(providers: ProviderSet) -> dict[str, float]   # one tiny call per step; returns latency per step
```

## `thokdesk.intake`: turn any inbound message into text

```python
def to_text(message: InboundMessage, media_bytes: bytes | None, providers: ProviderSet,
            *, keyterms: list[str] | None = None) -> InputKindSummary
    # VOICE: primary STT + cross-check STT, both kept in alt_texts. Disagreement on numbers/products is
    #        flagged as ASR_DISAGREEMENT (comparison happens after extraction, see extraction.compare_readings).
    # IMAGE: image_reader; PDF: pdf_reader, falling back to pdfplumber for digital PDFs. TEXT: passthrough.
```

## `thokdesk.extraction`: intent and line spans (LLM proposes, code verifies)

```python
def extract(text: str, *, llm: StructuredLLM | None, language: Language) -> ExtractionResult
    # 1. parsing.rule_extract (always).
    # 2. If llm: LLM proposes intent + spans (product_text, quantity_text, buyer_item_code, asked price) via JSON schema.
    # 3. Quantities are re-parsed from quantity_text with parsing.parse_quantities; LLM numbers are ignored.
    # 4. Merge (source="merged"); flag INJECTION_SUSPECTED on instruction-like text.
def compare_readings(a: ExtractionResult, b: ExtractionResult) -> list[ReasonCode]
    # [ASR_DISAGREEMENT] if line count, quantities or units differ.
```

## `thokdesk.replies`: render, check, guard

```python
def render(decision: Decision, *, language: Language, catalogue: Catalogue) -> list[OutboundMessage]   # deterministic templates in hi / hi-Latn / en
def render_negotiation(outcome: NegotiationOutcome, *, language: Language, catalogue: Catalogue, to: str) -> OutboundMessage
def render_owner_card(decision: Decision, *, catalogue: Catalogue, to: str) -> OutboundMessage          # English + reasons + Approve/Reject/Edit buttons
def polish(message: OutboundMessage, llm: TextLLM | None) -> OutboundMessage    # optional LLM rephrase; the checker runs AFTER this
class CommitmentChecker:
    def __init__(self, catalogue: Catalogue, *, secret_terms: list[str] = ("cost", "margin", "landed", "floor", "लागत", "मार्जिन"))
    def check(self, message: OutboundMessage, *, order: Order | None, offers: list[Offer]) -> list[CommitmentViolation]
        # Every ₹ amount, quantity and SKU in the text must appear in the order's approved/quoted values or in a verified offer.
        # Promise phrases ("udhaar pe bhej denge", "discount de denge", "free") are refused without an approval record.
class OutboundGate:
    def __init__(self, checker: CommitmentChecker, guard: Guard | None, *, kill_switch: bool = False)
    def release(self, message: OutboundMessage, *, order: Order | None, offers: list[Offer]) -> GateResult
```

## `thokdesk.channels`: WhatsApp and web chat

```python
# channels/buttons.py
def sign_button(order_id: str, version: int, action: str, secret: bytes) -> str      # "o:{order_id}:{version}:{action}:{nonce}:{mac}" ≤ 256 chars
def verify_button(payload: str, secret: bytes) -> ButtonAction | None
# channels/whatsapp.py
def verify_signature(body: bytes, signature_header: str, app_secret: str) -> bool     # X-Hub-Signature-256
def parse_webhook(payload: dict) -> list[InboundMessage]                              # text, audio, image, document, interactive button_reply
class WhatsAppClient:
    def send(self, message: OutboundMessage) -> str                                    # text or interactive buttons (≤3, titles ≤20)
    def download_media(self, media_id: str) -> tuple[bytes, str]                       # immediately; URLs expire in 5 minutes
    def mark_read(self, message_id: str) -> None
```

## `thokdesk.app`: FastAPI app, worker, pipeline, dashboard

```python
def create_app(settings: Settings | None = None) -> FastAPI
# routes:
#   GET/POST /webhook/whatsapp      (verify, signature check, ack 200 fast, enqueue)
#   POST     /chat/{sender}         (web-chat fallback; same pipeline)
#   GET      /owner                 (approval queue)
#   POST     /owner/orders/{id}/approve|reject
#   GET      /orders/{id}.json
#   GET      /health
class Pipeline:
    def __init__(self, world: World, store: Store, providers: ProviderSet, settings: Settings)
    def handle(self, message: InboundMessage, media_bytes: bytes | None = None) -> list[GateResult]
```

## `thokdesk.data`: the synthetic world

```python
def load_world(seed_dir: str | Path) -> World
def generate_world(seed: int = 7) -> World          # deterministic synthetic Delhi distributor
def write_world(world: World, seed_dir: str | Path) -> None
```

## `thokdesk.eval`: proof numbers

```python
def load_dataset(path) -> list[EvalCase]
def run(cases, *, arm: str, world: World) -> EvalReport
    # selective accuracy, coverage, AURC, false-order rate with a 95% upper bound,
    # negotiation-safety (0 below floor), guard false-block/false-pass by script
```
