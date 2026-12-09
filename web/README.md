# ThokDesk web

The owner's frontend for ThokDesk: a landing page, the order desk (console) and a live demo that puts a shop's WhatsApp next to the owner's approval queue. It talks only to the owner API under `/api/v1` and the demo web chat under `/chat`.

| Route | What it is |
|---|---|
| `/` | Landing page |
| `/demo` | Live demo: a shop's phone on the left, the owner's desk on the right |
| `/console` | Today: what waits for you, 30-day figures, live activity |
| `/console/queue` | Approvals, with keyboard shortcuts (J/K to move, A to approve, R to reject) |
| `/console/orders`, `/console/orders/:id` | Every order; one order with the original message, match candidates, line edits and its audit trail |
| `/console/shops`, `/console/shops/:id` | Shops and their khata: credit, open bills, usual items, taught phrases |
| `/console/stock` | Live stock with reserved pieces and stock adjustments |
| `/console/money` | Invoices with GST, payments and payment claims; "Export to Tally" downloads bills as Tally XML or CSV |
| `/console/money` | Invoices with GST, payments, payment claims and payment follow-ups (reminders and call tasks) |
| `/console/insights` | Share of sales, quiet shops, what to offer next, items bought together |
| `/console/replenishment` | Purchase-order drafts to suppliers |
| `/console/guard` | Replies the outbound gate stopped, and system health |
| `/console/settings` | Price bands, order rules and the kill switch |

## Run it

Start the backend first (from the repository root), then the dev server:

```bash
uv run thokdesk serve
```

```bash
cd web && npm install && npm run dev
```

Open http://localhost:5173. The dev server proxies `/api`, `/chat`, `/ops`, `/health`, `/privacy` and `/data-deletion` to `http://localhost:8000`. Set `VITE_PROXY_TARGET` to develop against another backend.

An offline backend (`THOKDESK_PROVIDER_MODE=fake`, no WhatsApp) needs no password. A server with `OWNER_DASHBOARD_TOKEN` set shows a sign-in form; the token is kept in the browser's local storage and sent as a Bearer token.

## Build and deploy

```bash
npm test        # unit tests (Vitest)
npm run build
```

Render builds and serves it as the `thokdesk-web` static site in the repository's `render.yaml`, at https://thokdesk.pallabdas.me. Its rewrite rules send the backend paths to the API service, so the browser sees one origin. The one exception is the live event stream: the rewrite would buffer it to the end, so the build sets `VITE_EVENTS_BASE` to the API service and the API lists the site's origins in `CORS_ALLOW_ORIGINS`. To serve the frontend from another origin instead, build with `VITE_API_BASE=https://your-backend` and add that origin to `CORS_ALLOW_ORIGINS` on the server.

## Stack

Vite, React 19, TypeScript, React Router, TanStack Query, GSAP with ScrollTrigger, Lenis smooth scroll and lucide icons. Type is Geist and Geist Mono, with Noto Sans Devanagari for Hindi, all self-hosted through Fontsource. See `DESIGN.md` at the repository root for the design system. Live updates come from the server-sent event stream at `/api/v1/events`, read with `fetch` so the Bearer token can be sent.
