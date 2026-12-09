# Design: cost-per-order-estimate

## Overview

The estimate is built entirely from data already in the audit log and prices the operator
supplies. No model is called; no price is invented. The feature touches four files:
`config.py`, `metering.py`, `types.ts`, and `Results.tsx`.

---

## 1. Configuration (`src/thokdesk/config.py`)

Add a field to `Settings`:

```python
model_prices: dict[str, float] = Field(default_factory=dict)
```

- Read from env var `MODEL_PRICES` as a JSON string (pydantic-settings handles the
  `json` extra type automatically for `dict` fields when the raw value is a JSON string).
- Default is an empty dict (no prices ⇒ no estimate).
- If the env value is not valid JSON pydantic raises a `ValidationError` at startup; this is
  the intended behaviour (REQ-4).

---

## 2. `model_stats()` changes (`src/thokdesk/app/metering.py`)

### New signature

`model_stats` gains an optional keyword argument:

```python
def model_stats(
    entries: Iterable[dict[str, Any]],
    *,
    since: datetime | None = None,
    prices: dict[str, float] | None = None,
) -> dict[str, Any]:
```

`prices` defaults to `None` (no estimate). The caller passes
`get_settings().model_prices or None`.

### Algorithm

After the existing per-model and per-order accumulation loop:

1. If `prices` is falsy (empty dict or None), set `cost_per_order = None`.
2. Otherwise:
   a. For every order that has at least one call to a priced model, sum
      `price * call_count` over all priced models in that order.
   b. Collect the per-order sums into a list `order_costs`.
   c. Collect `priced_models` = sorted keys that (i) appear in `prices` and (ii) appear in
      `per_model`.
   d. Collect `unpriced_models` = sorted keys in `per_model` that are **not** in `prices`.
   e. If `order_costs` is non-empty, set:
      ```python
      cost_per_order = {
          "estimate_usd": round(median(order_costs), 4),
          "basis": "per-call prices from MODEL_PRICES",
          "priced_models": priced_models,
          "unpriced_models": unpriced_models,
          "orders": len(order_costs),
      }
      ```
   f. If `order_costs` is empty (prices configured but no priced-model calls recorded with
      an `order_id`), keep `cost_per_order = None`.

The accumulation needs one additional data structure: for each `order_id`, maintain a
`dict[str, int]` of model → call count. This replaces the existing `sie_per_order` counter
(which only tracked SIE calls) with a general `calls_per_order: defaultdict[str, defaultdict[str, int]]`.
`sie_calls_per_order` output is preserved by summing models whose key starts with `"sie:"`.

---

## 3. API caller (`src/thokdesk/app/stats.py` or wherever `model_stats` is called)

Wherever `model_stats(entries)` is called in the app, pass
`prices=get_settings().model_prices or None`. No other logic changes.

---

## 4. TypeScript type (`web/src/lib/types.ts`)

Change the `cost_per_order` field in the `models` block from the literal type `null` to a
union:

```ts
cost_per_order:
  | null
  | {
      estimate_usd: number
      basis: string
      priced_models: string[]
      unpriced_models: string[]
      orders: number
    }
```

---

## 5. UI (`web/src/landing/Results.tsx`)

Inside `LiveTiming`, after the existing SIE-calls sentence, add a cost-per-order line:

- When `models.cost_per_order` is `null`:
  `No cost per order is shown: SIE returns no billed units, and no per-call price is configured.`
- When it is an object:
  `Cost per order: $X.XXXX estimate` with the `basis` string as a `title` attribute on the
  estimate span (accessible tooltip on hover) and in a `<small>` below for screen readers.

The sentence "no cost per order is shown: no billed price is recorded" is removed (the new UI
handles both states).

---

## 6. `.env.example`

Add after the Sarvam block:

```
# Per-call price estimate: JSON object mapping model key (as it appears in stats by_model)
# to a price in US dollars per call. Example: {"sie:whisper-large-v3-turbo":0.001}
# Leave empty to omit the cost_per_order field from /api/v1/stats.
MODEL_PRICES=
```

---

## Files touched

| File | Change |
|---|---|
| `src/thokdesk/config.py` | Add `model_prices` field |
| `src/thokdesk/app/metering.py` | Add `prices` param, compute estimate, refactor per-order tracking |
| `src/thokdesk/app/stats.py` (or inline route) | Pass `prices` to `model_stats` |
| `web/src/lib/types.ts` | Widen `cost_per_order` type |
| `web/src/landing/Results.tsx` | Render cost-per-order line |
| `.env.example` | Document `MODEL_PRICES=` |
| `tests/app/test_metering.py` | New test file (see below) |

---

## 7. Tests (`tests/app/test_metering.py`)

Four test cases, all using synthetic data:

1. **No prices** – `model_stats(entries)` (no `prices` arg) returns `cost_per_order=None`.
2. **Partial prices** – prices configured for one model only; result lists the priced model in
   `priced_models` and the un-priced one in `unpriced_models`; `estimate_usd` reflects only
   the priced model.
3. **Full prices** – all models priced; `estimate_usd` equals the expected median of per-order
   sums, rounded to 4 places.
4. **Malformed env** – `Settings(model_prices="{bad")` raises `ValidationError` (pydantic
   catches it at field validation).

---

## Error handling

- Bad JSON in `MODEL_PRICES`: pydantic raises `ValidationError` at startup; the process does
  not start. This is deliberate: a mis-typed price would silently produce wrong estimates.
- Empty `order_costs` with prices configured: `cost_per_order` stays `None`; no division or
  `median()` on empty list.
- `prices` keys that do not appear in `per_model`: silently ignored (no calls, no cost).
