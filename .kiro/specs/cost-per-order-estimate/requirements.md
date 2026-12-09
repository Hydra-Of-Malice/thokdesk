# Requirements: cost-per-order-estimate

## Background

`GET /api/v1/stats` returns a `models` block from `model_stats()` in
`src/thokdesk/app/metering.py`. The block reports measured call counts and latency per model,
and `"cost_per_order": null` because SIE Serverless does not return billed units. Judges ask
what an order costs to process. This feature adds an honest, opt-in estimate: the operator
supplies per-call prices via an environment variable and the system computes the median cost
per order from the recorded audit data.

---

## User stories

### US-1  Configuration

As an operator, I want to supply per-call prices for model keys through an environment variable
so that the desk can compute cost estimates without hard-coding any prices.

### US-2  Estimated cost per order

As a judge reviewing the desk, I want `cost_per_order` in the stats API to be an object (not
null) when prices are configured, showing a median estimate, which models were priced and which
were not, and the number of orders measured, so that I know what an order costs and how
confident the estimate is.

### US-3  No invented numbers

As an operator, I want the system to never produce a cost figure for an un-configured model
so that the estimate is never higher or lower than what I approved.

### US-4  Website display

As a judge viewing the landing page, I want the cost-per-order field to say "set MODEL_PRICES
to estimate" when no price is configured, and show the dollar figure labelled "estimate" when
one is available, so that I understand the status at a glance.

### US-5  Env-file documentation

As an operator setting up the desk, I want `.env.example` to include a commented
`MODEL_PRICES=` entry so that I know the variable exists and what format it takes.

---

## Acceptance criteria (EARS form)

**REQ-1** WHEN `MODEL_PRICES` is not set (or is an empty JSON object),
THE SYSTEM SHALL return `"cost_per_order": null` from `model_stats()`.

**REQ-2** WHEN `MODEL_PRICES` contains a JSON object mapping at least one model key to a
dollar price per call, AND audit entries exist for orders that used at least one priced model,
THE SYSTEM SHALL return `cost_per_order` as an object with the keys:
- `estimate_usd` – median per-order sum of priced calls, rounded to 4 decimal places
- `basis` – the string `"per-call prices from MODEL_PRICES"`
- `priced_models` – list of model keys that have a configured price and appear in the data
- `unpriced_models` – list of model keys that appear in the data but have no configured price
- `orders` – number of orders used to compute the median

**REQ-3** WHEN `MODEL_PRICES` contains prices for some models but not all models present in
the audit data, THE SYSTEM SHALL include the un-priced model keys in `unpriced_models` and
compute the estimate using only the priced models.

**REQ-4** WHEN `MODEL_PRICES` is set to a string that is not valid JSON,
THE SYSTEM SHALL raise a `ValidationError` at settings load time (pydantic-settings behaviour).

**REQ-5** WHEN the `models` block is rendered on the website and `cost_per_order` is null,
THE SYSTEM SHALL display the text "No cost per order is shown: SIE returns no billed units, and no per-call price is configured.".

**REQ-6** WHEN the `models` block is rendered on the website and `cost_per_order` is an
object, THE SYSTEM SHALL display the `estimate_usd` value labelled as an estimate, with the
`basis` string visible (on hover or in small text below the figure).

**REQ-7** WHEN `.env.example` is read, THE SYSTEM SHALL contain a `MODEL_PRICES=` line with a
comment explaining the JSON format.
