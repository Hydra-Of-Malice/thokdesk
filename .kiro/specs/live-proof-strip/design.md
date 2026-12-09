# Design: live-proof-strip

## Backend
`business_stats` in `src/thokdesk/app/queries.py` already scans up to `STATS_SCAN_LIMIT` orders. It adds `last_order_at`: the max `created_at` over that full scan (not only the 7-day window), as a UTC ISO string, or `None`. No other field changes. Test in `tests/app/test_api_actions.py` style: null before any order, equal to the order's `created_at` after one.

## Frontend
- `web/src/lib/types.ts`: `Stats.last_order_at: string | null`, and a `Health` type (`status`, `mode`, `whatsapp`, `queue`, optional `error`).
- `web/src/lib/queries.ts`: `useHealth()` (`/health`, `refetchInterval: 60_000`, `retry: false`) and `useLiveStats()` (`/api/v1/stats?days=7`, same interval, `retry: false`, key `['stats','live']`). `useStats` is untouched.
- `web/src/landing/LiveStrip.tsx`: renders a `section.live` with a "Live now" label and a list of figures. Each state is one of loading (dash), error ("Live data unavailable"), or value. Relative time is computed from `last_order_at` against the render time and recomputed on each poll (`dataUpdatedAt`).
- `Landing.tsx`: `<LiveStrip />` right after `<WhatsAppTry />`.
- `landing.css`: `.live*` rules reusing `--rule`, `--ink-*`, `--carbon`, `--khata`, `--t-xs`. The status dot pulses only inside `@media (prefers-reduced-motion: no-preference)`.

## Notes
`/api/v1/stats` sits behind the owner token. On a deployment with a token and a visitor without one, stats returns 401 and the strip shows "Live data unavailable" for the order figures. This is honest and is not worked around.
