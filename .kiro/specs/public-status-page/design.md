# Design: public-status-page

## Data
No backend change. `GET /api/v1/stats` already returns `per_day: [{date, orders, approved, value_paise}]` and `models: {by_model, failed_calls, readback_seconds}`, so `orders_by_day` is not added (REQ-9).

`web/src/status/useStatus.ts` holds three react-query hooks (`/health`, `/api/v1/meta`, `/api/v1/stats?days=7`) with `refetchInterval: 30_000`, `retry: false` so a failure shows at once. Types `Health`, `Meta`, `Stats` are reused from `lib/types.ts`. A `useSecondsSince(timestamp)` hook ticks once a second for the "checked N s ago" label; the timestamp is the newest `dataUpdatedAt` / `errorUpdatedAt` of the three queries.

## Components (`web/src/status/`)
- `Status.tsx` (default export, lazy route `/status`): nav, intro, three sections, links, footer. Reuses `landing.css` shell classes (`ld`, `ld-nav`, `ld-foot`).
- Service checks: a bordered list of rows, each with a dot (`is-up` green, `is-down` red, grey while loading), a name, a state word and detail text (REQ-2 to REQ-6).
- Models: a table (model, calls, median ms) styled like `brief-table`, then failed calls and read-back figures (REQ-7, REQ-8).
- Orders per day: `<ul>` of rows, each a date, a bar (`width: orders/max`) and the count (REQ-9).
- `status.css`: tokens only (`--rule`, `--sheet`, `--carbon`, `--khata`, `--font-mono`, `--t-*`); no animation beyond a bar width transition disabled under `prefers-reduced-motion`.

## Wiring
`App.tsx` gets `const Status = lazy(...)` and `<Route path="/status">`. `Landing.tsx` gets a `Link` to `/status` after Brief (REQ-13).

## Tests
Existing tests cover `per_day`. Verification is `npm run build`, `npm run lint`, pytest and ruff.
