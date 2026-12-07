# `thokdesk.rules`: the decision engine

Deterministic code that turns a matched order into a decision: **ACCEPT**, **PART_FILL**, **ASK**, **HOLD** or **REJECT**, with reason codes, button-sized clarifications and plain-English explanation lines. No model is involved and nothing is written anywhere. `decide` never changes the order's status or version; `thokdesk.orders.transition` does that.

## Public API

```python
from thokdesk.rules import (
    DecisionContext,  # customer, ledger, stock (by sku_id), history, today,
    #                   owner_credit_override=False, readings={}
    Quoter,  # Protocol: quote_line(...) -> LineQuote, check_mov(...) -> list[ReasonCode]
    RulesPolicy,  # thresholds with documented defaults
    ledger_summary,  # (customer, invoices, today) -> LedgerSummary
    credit_hold_reasons,  # (customer, ledger, order_value_paise, policy) -> list[ReasonCode]
    credit_check,  # same arguments -> CreditCheck: the reasons, their figures and explanation
    CreditCheck,
    resolve_quantities,  # (order, catalogue) -> Order, trade units to integer pieces
    decide,  # (order, ctx, engine: Quoter, catalogue, *, policy=None) -> Decision
)
```

`engine` is typed as the `Quoter` Protocol, so this module does not depend on how pricing is implemented. `thokdesk.pricing.PriceEngine` satisfies it, and `tests/rules/test_with_price_engine.py` checks that. The other tests use a small stub. Money is formatted with `thokdesk.pricing.format_inr`, the single source of money formatting.

## What `decide` does

Each line passes through a series of gates. The first gate that fails turns the line into **one** clarification:

| Gate | Fails when | Line code | `Clarification.kind`, options |
|---|---|---|---|
| Match | `match` is missing, `AMBIGUOUS` or `NO_MATCH` | `AMBIGUOUS_MATCH` / `NO_MATCH` | `sku`: up to 3 candidates for ambiguous matches; none for no match (it says so instead of guessing) |
| Reading | the line carries `ASR_DISAGREEMENT` or `OCR_LOW_CONFIDENCE` from intake | (kept) | `asr`: the current reading, which the buyer can confirm |
| Quantity | no quantity, or a quantity of 0 or less | `QTY_MISSING` | `quantity`: the shop's usual quantity in whole units, if the unit and history are known |
| | no unit, or a unit that does not apply (inner for a SKU without inners, kg, bag) | `UNIT_MISSING` | `unit`: "2 peti (48 pcs)", "2 dabba (12 pcs)", "2 pcs" |
| | the piece count is not a whole number (1.5 peti of a 25-piece case = 37.5) | `QTY_ANOMALY` | `quantity`: the whole units either side, "1 peti (25 pcs)", "2 peti (50 pcs)" |
| History | pieces > 3 × the shop's largest past quantity, or > 5 × its median | `QTY_ANOMALY` | `quantity`: "50 peti (1200 pcs)" or the usual "5 peti (120 pcs)". Skipped once the line carries `CUSTOMER_CONFIRMED` |

A line that passes every gate is then checked against stock and priced:

- **Stock.** Full fill → `OK`. Part fill → `PART_FILLED`, rounded down to whole units of the unit ordered by default. Nothing available, less than one unit available, an inactive SKU or a SKU missing from `ctx.stock` → `OUT_OF_STOCK`. Lines of the same SKU share the stock left over by earlier lines.
- **Price.** `engine.quote_line` prices the filled quantity, in the unit ordered when the fill is a whole number of those units and in pieces otherwise. The quote's reason codes (such as `BELOW_MOQ_STANDARD_RATE`) are copied onto the line. If the price book has a gap, `PricingError` propagates; an order is never priced by guesswork.

Then the order-level rules run:

| Rule | Order code | Effect |
|---|---|---|
| outstanding + this order's subtotal > `credit_limit_paise` | `CREDIT_LIMIT_EXCEEDED` | HOLD |
| oldest unpaid invoice is more than `overdue_grace_days` (7) **days past its due date** (`due_on` already includes the customer's credit days, so they are not added again) | `OVERDUE_INVOICE` | HOLD |
| either credit rule fires and `ctx.owner_credit_override` is set | `OWNER_CREDIT_OVERRIDE` instead of the two codes above | no hold; the credit facts stay in the explanation |
| `customer.sender_tier` is UNKNOWN or BLOCKED (or upstream set the code) | `UNKNOWN_SENDER` / `BLOCKED_SENDER` | HOLD |
| upstream set `ASR_DISAGREEMENT` / `OCR_LOW_CONFIDENCE` on the order | (kept) | ASK (`asr`), offering each distinct reading in `ctx.readings` |
| upstream set `POSSIBLE_DUPLICATE_ORDER`, or `FORWARDED_MESSAGE` with `ask_on_forwarded` | (kept) | ASK (`duplicate`: "Naya order" / "Pehle wala hi") |
| `engine.check_mov`, only once nothing is left to ask | `BELOW_MOV` | informational; standard rate applies |

**Precedence:** HOLD > ASK > REJECT (nothing at all can be supplied, or the order is empty) > PART_FILL > ACCEPT. A held order keeps its clarifications, so they can be asked after the owner clears the hold. Other upstream codes, such as `INJECTION_SUSPECTED`, pass through unchanged as signals.

**The credit check is shared with approval.** `credit_check` runs `credit_hold_reasons` and returns a `CreditCheck`: the reasons, the explanation lines above, and the figures they used (`outstanding_paise` before the order, `exposure_paise` with it, `credit_limit_paise`, `overdue_paise`, `oldest_overdue_days`, `overdue_grace_days`, `as_of`). `decide` uses it for the draft. `orders.Store.approve_order` calls it again inside the approval transaction on the shop's balance at that moment, so an order drafted against headroom that another approved order has since used is held instead of invoiced (see `src/thokdesk/orders/README.md`, "Credit recheck at approval").

**Owner credit override.** `DecisionContext.owner_credit_override=True` says the owner has lifted this order's credit hold; the caller passes it only from a recorded owner decision (the app reads it from the order's audit log). The credit-limit and overdue rules still run and their explanation lines stay, followed by "The owner lifted the credit hold on this order, ...", but their codes are replaced by `OWNER_CREDIT_OVERRIDE` and they no longer hold the order. Nothing else changes: sender holds, every line gate and its question, stock, price and MOV apply as before. `OWNER_CREDIT_OVERRIDE` is a derived code, so it appears only while a credit rule would otherwise have held the order.

**Whole-message readings.** When the order itself (not a line) carries `ASR_DISAGREEMENT` or `OCR_LOW_CONFIDENCE`, the two readings found different lines. Each distinct reading in `DecisionContext.readings` (for a voice note, the `thokdesk.intake` `alt_texts` keys `stt_primary` and `stt_crosscheck`, in that order) becomes an option of one order-level `asr` question, up to `max_clarification_options`. Labels come from `labels.reading_labels`: a reading that fits is shown whole, a longer one from the first word where the readings differ ("…aur maggi 2 dabba"), or by its last words if it ends before that point ("…10 wala 1 peti"). With fewer than two distinct readings (whitespace and case ignored) the question has no options.

`Decision.reason_codes` is the order codes followed by every line code, without repeats. `Decision.explanation` has one English line per finding, then a closing `Decision: ...` line.

**Re-running is safe.** Codes that `decide` derives (stock, price, quantity, credit, MOV) are dropped and recomputed on every call. Upstream codes are kept until the caller removes them, for example after the buyer answers the question they raised. When the buyer confirms an unusually large quantity, the caller adds `CUSTOMER_CONFIRMED` to the line so the history check does not ask again.

## Clarification options

Labels fit WhatsApp's 20-character button limit, are unique within a question, and use the buyer's language for unit words (peti / पेटी / case). A set of SKU candidates uses one naming style for every option, the first style in which all labels fit and differ: "Lux Rose 100 g" / "Lux Jasmine 100 g". `option_values` are what the pipeline applies when the buyer taps an option:

| kind | option value | apply as |
|---|---|---|
| `sku` | SKU id | `sku_id`, and mark the match MATCHED |
| `unit` | `UnitKind` value (`"case"`) | `unit` |
| `quantity` | quantity **in the line's unit** (`"5"`, `"1.5"`) | `qty_in_unit` |
| `asr` | `"<line_no>\|<qty>\|<unit>"` | `qty_in_unit` and `unit`; drop the reading code |
| `asr` (order level, `line_no` None) | `"reading:<key>"`, a key of `DecisionContext.readings` | re-read the whole order from that reading; drop the order's reading code |
| `duplicate` | `"new"` or `"duplicate"` | on `new`, drop `POSSIBLE_DUPLICATE_ORDER` and `FORWARDED_MESSAGE` |

Quantity options are always whole units (or the buyer's own quantity), so applying one can never produce a fractional piece count.

## `RulesPolicy` defaults

| Field | Default | Meaning |
|---|---|---|
| `anomaly_max_multiplier` | 3.0 | ask if pieces > 3 × the largest past quantity |
| `anomaly_median_multiplier` | 5.0 | ask if pieces > 5 × the median past quantity |
| `anomaly_min_times_ordered` | 1 | history is used only after this many past orders of the SKU |
| `overdue_grace_days` | 7 | hold if the oldest unpaid invoice is more than 7 days past its due date |
| `part_fill_whole_units` | True | part-fill in whole cases or boxes, not 4 peti + 7 pcs |
| `ask_on_forwarded` | True | a forwarded order is asked about like a possible duplicate |
| `max_clarification_options` | 3 | WhatsApp allows 3 reply buttons |
| `button_label_max_chars` | 20 | WhatsApp button title limit |

These defaults are synthetic and should be confirmed with the distributor.

## Pack and variant choices

When the product phrase and any written pack or price cues fit multiple in-stock packs or
variants, the line gets `PACK_SIZE_AMBIGUOUS` and the shop gets SKU choice buttons. A learned
shop phrase can resolve the choice. Purchase history resolves it when one available SKU accounts
for at least 80% of the shop’s orders within the family and was bought at least three times.
A shop’s item code or an explicit SKU choice from the shop or owner takes precedence.
When packs share a price or size, a complete catalogue alias with an explicit pack cue can
identify one of them even when its calibrated score would otherwise lead to a question.

## Files

| File | Contents |
|---|---|
| `engine.py` | `decide`, order-level rules, action precedence |
| `lines.py` | per-line gates, stock and pricing |
| `packs.py` | deterministic pack and variant choices using stock and shop history |
| `context.py` | `DecisionContext` |
| `quantities.py` | `resolve_quantities`, unit → pieces |
| `ledger.py` | `ledger_summary`, credit-hold rules, `credit_check` |
| `clarify.py` | `Clarification` builders |
| `labels.py` | button-sized labels, unit words per language |
| `explain.py` | explanation lines |
| `policy.py` | `RulesPolicy` |
| `quoter.py` | the `Quoter` Protocol |

## Limitations

- The credit check counts invoices only. Orders still waiting for approval do not reduce headroom at draft time, so two drafts from one shop can both pass; the store checks credit again at approval, which holds the one that no longer fits.
- The subtotal is the sum of `LineQuote.line_total_paise`. GST handling follows whatever pricing puts in that field.
- A fractional piece count uses `QTY_ANOMALY`, because the domain has no dedicated code for it.
- A disputed voice reading of one line offers only the current reading as a button, because the alternative reading is not carried on `OrderLine`. A disputed whole message offers every reading the caller passes in `DecisionContext.readings`.
- Anomaly thresholds are static multiples. Festival-season demand may need seasonal thresholds.
