# Tasks: cost-per-order-estimate

## Task list

- [x] **T-1** Add `model_prices` setting to `src/thokdesk/config.py`
  _Requirement: REQ-1, REQ-4_
  Add `model_prices: dict[str, float] = Field(default_factory=dict)` to `Settings`.
  Read from env `MODEL_PRICES` as a JSON string. No default prices.

- [x] **T-2** Refactor per-order call tracking and add `prices` param to `model_stats()`
  _Requirement: REQ-1, REQ-2, REQ-3_
  Replace the `sie_per_order` counter with a general `calls_per_order` dict-of-dicts.
  Preserve `sie_calls_per_order` output. Add `prices` keyword arg; compute
  `cost_per_order` object when prices are supplied and data exists, else keep `None`.

- [x] **T-3** Pass `model_prices` from settings to `model_stats()` in the API route
  _Requirement: REQ-2_
  Find the call site(s) of `model_stats()` in the app layer and pass
  `prices=get_settings().model_prices or None`.

- [x] **T-4** Update TypeScript type for `cost_per_order`
  _Requirement: REQ-5, REQ-6_
  In `web/src/lib/types.ts`, widen `cost_per_order` from `null` to
  `null | { estimate_usd: number; basis: string; priced_models: string[]; unpriced_models: string[]; orders: number }`.

- [x] **T-5** Update landing-page `LiveTiming` component
  _Requirement: REQ-5, REQ-6_
  In `web/src/landing/Results.tsx`, replace the static "no cost per order" sentence with
  conditional rendering: null → prompt to set MODEL_PRICES; object → dollar figure labelled
  "estimate" with basis visible.

- [x] **T-6** Add `MODEL_PRICES=` to `.env.example`
  _Requirement: REQ-7_
  Add entry with a comment explaining the JSON format and that it is optional.

- [x] **T-7** Write tests in `tests/app/test_metering.py`
  _Requirement: REQ-1, REQ-2, REQ-3, REQ-4_
  Four cases: no prices (null), partial prices (unpriced listed), full prices (correct
  median), malformed MODEL_PRICES (ValidationError). Use obviously synthetic values.

- [x] **T-8** Run checks and fix any failures
  `uv run pytest -q`, `uv run ruff check .`, `npm --prefix web run build`.
