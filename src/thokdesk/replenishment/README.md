# `thokdesk.replenishment`: an explainable pre-ordering assistant

The order desk records what retailers ask for (secondary sales). This module turns that record into a **suggested purchase order** from the distributor to the company, CFA or super-stockist, for the warehouse manager to review.

Every line says *why* in English and Hindi. Hard rules hold back anything risky. A person must approve the PO, and nothing is ever sent automatically.

In the demo it runs once, when a retailer order cannot be fully filled: "draft PO for the warehouse, waiting for approval".

It is pure Python plus numpy. It makes no network calls and uses no language model, and the same inputs always give the same PO. Money is integer paise.

## Public API

```python
from thokdesk.replenishment import (
    draft_purchase_order, demand_from_orders, check_inbound_invoice,
    forecast_history, demand_pattern, abc_classes, ses, croston, sba, tsb,
)

def draft_purchase_order(
    world: World,
    demand: Mapping[str, DemandHistory],          # by sku_id
    terms: Mapping[str, SupplierTerms],           # by sku_id; exactly ONE supplier per call
    policy: ReplenishmentPolicy,
    *,
    trigger_order: Order | None = None,           # its unfilled pieces become backorders
    positions: Mapping[str, StockPosition] | None = None,  # on order, near-expiry, expiry returns
    company_asks: Sequence[CompanyAsk] = (),      # salesman / scheme quantities, checked for push
    po_draft_id: str | None = None,               # default "PO-<supplier>-<yyyymmdd>[-<order>]"
) -> DraftPurchaseOrder
    # status AWAITING_APPROVAL when there are lines, DRAFT when nothing is orderable.
    # Raises ValueError if terms name more than one supplier.

def demand_from_orders(
    orders: Iterable[Order], catalogue: Catalogue, *,
    histories: Iterable[CustomerHistory] = (), end_on: date | None = None, window_days: int = 56,
) -> dict[str, DemandHistory]
    # Daily requested pieces (not filled pieces) from APPROVED orders; removed and unclear lines
    # skipped. SKUs without dated orders fall back to an estimate from CustomerHistory
    # (source=CUSTOMER_HISTORY, confidence capped at MEDIUM).

def check_inbound_invoice(
    po: DraftPurchaseOrder, invoice_lines: Sequence[InvoiceLine],
    terms: Mapping[str, SupplierTerms], *, min_shelf_life_fraction: float = 0.6,
) -> list[RuleFinding]                            # R9 hook; every finding holds stock acceptance

class DraftPurchaseOrder:                         # frozen pydantic model
    def approve(self, approved_by: str, *, at: datetime | None = None, note: str | None = None) -> DraftPurchaseOrder
    def reject(self, rejected_by: str, *, at: datetime | None = None, note: str | None = None) -> DraftPurchaseOrder
    # approve() is the only way to reach APPROVED (from AWAITING_APPROVAL; raises POStateError otherwise).
    # requires_human_approval is always True and auto_send_allowed is always False.
```

### Models (`models.py`)

| Model | What it holds |
|---|---|
| `DemandHistory` | `sku_id`, `period_days` (1 or 7), `end_on`, `pieces` (oldest first), `source` |
| `SupplierTerms` | `supplier_id`, `lead_time_days`, `case_pack`, `moq_cases`, `price_per_case_paise`, `shelf_life_days`, `new_launch`, `discontinued` |
| `ReplenishmentPolicy` | review period, service level per ABC class, `max_cover_days`, `cash_budget_paise`, expiry-prone categories and shelf-life cap, push thresholds, pre-buy days, `price_events`, festival `uplifts`, trial size |
| `PriceEvent` | a HIKE, CUT or MRP_CHANGE for SKUs or categories, with an effective date and size in bp |
| `DemandUplift` | a festival multiplier (> 1, at most `max_uplift_factor` = 1.5) over a date window |
| `StockPosition` | on-order pieces, near-expiry pieces, expiry returns in the last 90 days |
| `CompanyAsk` | cases someone asked for, the source, and whether they used "target" language |
| `SuggestedPOLine` | `sku_id`, `cases`, `pieces`, `line_total_paise`, `abc_class`, `reason_codes`, `reason_en`, `reason_hi`, `confidence`, `forecast` (`ForecastDetail`), `math` (`OrderMath`), `findings` |
| `HeldLine` | `requested_by`, `requested_cases`, `allowed_cases`, `held_cases`, codes, reasons, findings |
| `POQuestion` | a question for the warehouse manager, in English and Hindi |
| `RuleFinding` | `code`, `action` (NOTE / HOLD_LINE / HOLD_EXCESS), `facts`, `reason_en`, `reason_hi`, optional question |
| `DraftPurchaseOrder` | status, lines, held lines, questions, `total_paise`, `budget_paise`, `deferred_paise`, PO-level findings, summaries |

Reason codes are `ReplenishmentReason` values (`codes.py`), separate from `thokdesk.domain.ReasonCode`.

## How a line is computed

1. **Classify** (`classify.py`).
   - ABC by sales value at the purchase rate: A is the top ~80%, B the next ~15%, C the rest (notes §2, inference step 1).
   - Demand pattern by the Syntetos–Boylan–Croston (2005) cut-offs: **ADI 1.32**, **CV² 0.49** (notes §2).
   - ADI is periods ÷ non-zero periods. CV² is the population variance of the non-zero sizes ÷ their mean².
2. **Forecast** (`forecast.py`, numpy only):

   | Class | Method | Why (notes §2) |
   |---|---|---|
   | smooth, erratic | SES, α = 0.2 | standard for regular demand |
   | intermittent, lumpy | **SBA**: Croston (α = 0.1) × (1 − α/2) = × 0.95 | Croston is biased (Syntetos & Boylan 2001); 0.95 is StatsForecast's `CrostonSBA` |
   | sales stopped (trailing zeros ≥ 14 days and ≥ 3 × ADI) | **TSB** (α_d = α_p = 0.1) | decays when a SKU stops selling; Croston keeps ordering (notes scenario 8) |
   | no demand | none (0) | |

   - Croston follows FPP3 §13.2 and StatsForecast conventions: the first interval is the first sale's index + 1.
   - The variance is the mean squared one-step-ahead error over the last 28 days.
   - Weekly series are converted to days: mean ÷ 7, variance ÷ 7.
3. **Festival uplift.** A matching `DemandUplift` that overlaps today + horizon multiplies mean and σ. It is capped at 1.5× and always shown as its own line (notes §2, step 3).
4. **Order-up-to (R, S)** (`policy.py`). This is the depot formula MSL = daily dispatch × lead time + safety stock (notes §1), as a periodic-review policy (notes §2, step 4):
   - `H = review + lead`
   - `S = mean × H + z × σ × √H`
   - `z` comes from the class service level: A 0.95, B 0.90, C 0.85.
5. **Net need:**
   - `S − (available + on order − backorders)`;
   - available is on hand minus reserved;
   - backorders are the trigger order's unfilled pieces, so stock-outs do not hide demand (notes §1).
6. **Round up to whole cases, then lift to the company MOQ.**
7. **Pre-buy.** A confirmed HIKE within 14 days adds `prebuy_extra_days` (5) × mean. This applies only to long-shelf-life SKUs (≥ 180 days) that are not expiry-prone (R6, scenario 4).
8. **Cover cap.** Cover after receipt must be ≤ `max_cover_days` (21; notes §1: healthy cover is 12–21 days). For expiry-prone SKUs it must also be ≤ shelf life × 0.3 (R3).
9. **Cash budget.** Greedy allocation in this order:
   - class A, then B, then C (R2: "trim C-class lines, then B-class");
   - within a line, demand-justified cases before pre-buy cases;
   - then lowest current cover;
   - lines that cannot reach their MOQ get nothing.

   Deferred cases become held lines.
10. **Confidence.** `score = history × pattern × 1/(1 + spread) × 0.9^adjustments`. HIGH ≥ 0.7, MEDIUM ≥ 0.45, otherwise LOW.
    - history = days ÷ 56;
    - pattern weight: smooth 1.0, erratic and intermittent 0.8, lumpy 0.6;
    - spread = σ√H ÷ (mean × H);
    - adjustments are an uplift or a pre-buy;
    - estimated demand is capped at MEDIUM (notes §2, confidence inference).

## Hard rules (`rules/`, notes §5)

| Rule | Code(s) | Effect |
|---|---|---|
| R1 never auto-send | `NEVER_AUTO_SEND` | always on the PO; frozen model, `approve()` only, `auto_send_allowed: Literal[False]` |
| R2 budget | `BUDGET_DEFERRED` | cases over the cash budget are held, with current cover shown as the stock-out risk |
| R3 max cover | `MAX_COVER_CAPPED`, `SHELF_LIFE_CAPPED`, `CASE_EXCEEDS_CAP` | trims to the cap; if even the MOQ breaks the cap, holds the line and asks |
| R4 expiry-prone | `EXPIRY_PRONE` | shelf life ≤ 180 days, expiry-prone category, expiry returns or near-expiry stock: no pre-buy or scheme top-ups, shelf-life cap, FEFO reminder |
| R5 push | `PUSH_DETECTED`, `COMPANY_ASK_ABOVE_NEED` | the PO keeps the demand-justified quantity. The excess is held. It is called a push if it is > 30% above need, adds > 7 days of cover, has no sales behind it, or uses target language |
| R6 price events | `PRICE_HIKE_PREBUY`, `PREBUY_BLOCKED`, `PRICE_DROP_PAUSE` | pre-buy before a hike (with the saving shown); a cut or MRP change pauses buying and asks |
| R7 data quality | `LOW_HISTORY`, `ESTIMATED_HISTORY`, `CASE_PACK_MISMATCH`, `MISSING_DATA` | < 28 days of history: hold and ask "how many cases?". Unknown SKU or supplier: ask |
| R8 new / discontinued | `NEW_SKU_TRIAL`, `DISCONTINUED` | new SKU: trial of 1 case (≥ MOQ) at LOW confidence, review in 14 days; discontinued: never ordered |
| R9 inbound invoice | `INVOICE_*` | `check_inbound_invoice` flags an unapproved PO, lines not on the PO, short or extra supply, a rate above the PO, and batches with < 60% shelf life left |

Explanation-only codes: `ORDER_UP_TO`, `MOQ_APPLIED`, `BACKORDER_ADDED`, `FESTIVAL_UPLIFT`, `DEMAND_STOPPED`.

**Traceability.** Every number in a reason or question comes from a computed field (`OrderMath`, `ForecastDetail`, `Confidence`) or from the finding's `facts`. `tests/replenishment/test_demo.py` checks this for every line, every held line and the summary.

## Worked example (synthetic, `tests/replenishment/factories.py`)

The setup, all synthetic:

- Five SKUs, 8 weeks of daily demand, today 18 Dec 2026.
- Review every 3 days, lead time 2 days.
- Cash budget ₹23,100.
- A shop asked for 192 noodle packs and got 40.

The draft:

> Order ORD-0042 was short by 152 pcs. Draft PO PO-SS-DEL-01-20261218-ORD-0042 to SS-DEL-01: 4 line(s), 14 cases, ₹23,040. Cash budget ₹23,100; ₹540 deferred. 2 held, 0 question(s). Not sent: waiting for your approval.

**Part-fill, noodles (A):**

> Sells ~85.4/day (smooth, exponential smoothing, 56 days of sales). Cover 5 days (3 to next order + 2 delivery): 427.1 + safety 87.5 = 515 pcs. Stock 0 - 152 owed to shops = -152 -> need 667 pcs -> 7 case(s) of 96. Includes 152 pcs short on order ORD-0042. Order 7 case(s) = 672 pcs, ₹8,064.
>
> रोज़ ~85.4 पीस बिकते हैं (नियमित बिक्री, 56 दिन का रिकॉर्ड)। … स्टॉक 0 - दुकानों का बकाया 152 = -152 -> 667 पीस कम -> 7 केस (96 पीस/केस)। …

The other four scenarios in the same draft:

- **Festival bump, chocolates (A).** The Christmas–New Year uplift ×1.4 lifts the rate from 4.6 to 6.5 a day, so the draft orders 2 cases.
- **Price-hike pre-buy, detergent (A).** Demand alone needs 1 case. The 8% rise on 22 Dec adds 2 cases, "saving about ₹422.40".
- **Near-expiry hold, cream biscuit (B).** The SKU has a 120-day shelf life, 36 pieces returned for expiry and 24 pieces near expiry. The salesman's month-end "target" ask of 20 cases becomes:
  - the PO keeps **2** cases;
  - **18** cases are held: "Possible push … they add 43.4 days of cover (900% above need). The request uses target language. 20 cases would mean 50.2 days of cover, above the 21-day limit … Sell the near-expiry stock first (FEFO)."
- **Cash cap, dish bar (C).** The line is deferred: "Cash budget ₹23,100: 1 of 1 case(s) (₹540) deferred to the next order. Stock now lasts 1.3 days, so it may run short."

## Limitations

- **Missing inputs.** `SupplierTerms` (lead time, MOQ, purchase rate, shelf life) and `StockPosition` (open POs, expiry data) are not in `World` or the seed data yet. The caller must supply them, and all values in tests are synthetic.
- **Fixed smoothing constants.** α values are fixed, not optimised. ADIDA/IMAPA and prediction intervals are not implemented. σ assumes independent days and ignores lead-time variability.
- **Coarse uplift.** It applies to the whole horizon if the window overlaps it at all, and it does not prorate.
- **Estimated history is a reconstruction.** The `CustomerHistory` fallback assumes the summaries cover the last `window_days`.
- **One supplier per call.** Pre-buy savings use the current purchase rate × the announced change.
- **No minimum order value and no FTL rule.** Only the per-SKU MOQ is enforced. The research found no public source for the others (notes §1, Gaps).
- **Simple budget allocation.** The greedy allocation is not an optimal knapsack.
