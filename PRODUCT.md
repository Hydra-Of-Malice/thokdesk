# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Infer-a-Thon judges (primary for now).** They open the landing page and the live demo, usually for a minute or two, and decide whether this is a real, working agentic business. The landing page and demo must make the mechanism clear within seconds and look like a polished product.
- **A distributor owner and clerk (the product's real user).** A Delhi FMCG distributor supplying hundreds of kirana shops. They approve WhatsApp orders, check credit and stock, and answer price asks, on a laptop at the counter and on a phone between calls.

## Product Purpose

ThokDesk reads WhatsApp orders that arrive as Hinglish and Hindi texts, Hindi voice notes, photos of handwritten chits and PDF purchase orders. It turns each into a typed, priced order draft from the distributor's own rate card, checks credit, stock and minimum-order rules, and asks the shop when it is unsure. Nothing that commits money goes out until the owner approves. Success: orders get booked correctly with one tap, and no price or credit is promised that the owner did not approve.

## Positioning

Reading Hindi orders is common. ThokDesk's difference is what happens after reading: models never decide numbers (a deterministic parser and price engine do), the desk abstains and asks instead of guessing, every outgoing reply passes a commitment checker and a guard model, and the owner's tap is the last step, recorded in a hash-chained audit log.

## Operating Context

WhatsApp (Cloud API or Twilio sandbox) and a web-chat fallback. FastAPI backend on Render with Postgres; owner API under `/api/v1` with a Bearer token; server-sent events for live updates. Trade vocabulary: peti (case), dabba (inner), darjan (dozen), udhaar (credit), kirana (corner shop), khata (ledger).

## Capabilities and Constraints

- Frontend lives in `web/` (Vite, React, TypeScript, React Router, TanStack Query). It must keep working against the existing API: approvals, order detail and edits, shops and credit, stock, invoices and payments, insights, replenishment drafts, guard, settings and kill switch, and the live demo chat.
- Everything is hosted on Render: the API service, its Postgres database and the frontend as a static site at https://thokdesk.pallabdas.me.
- Demo data is synthetic and must be labelled as such where a visitor could mistake it for real.

## Brand Commitments

- Name: ThokDesk. थोक (thok) means wholesale.
- The user explicitly wants the look to sit alongside getmaxim.ai (Bifrost), rainbrand.com, litellm.ai and framer.com, at their craft level, with polished motion (GSAP, Lenis). The previous bill-book look (condensed Anek Devanagari, Tiro serif, indigo glow hero) is rejected entirely.

## Evidence on Hand

- Held-out test results in `eval/runs/default-test.md`: 95.9% right action on order messages, 0 of 29 counter-offers below floor, 0 of 11 credit holds missed, 60.2% of lines auto-accepted, 2 of 38 committed orders wrong (95% upper bound 15.7%), checker over-blocks 6 of 33 safe replies.
- Architecture decisions in `docs/adr/`.
- No customers, testimonials, pricing or deployment claims exist; do not invent them.

## Product Principles

1. Show the mechanism, do not describe it: a real message becoming a priced order.
2. Numbers come from rules, never from a model, and the interface says where each number came from.
3. Unsure means ask; the interface makes abstention look like a feature, not a failure.
4. The owner's tap is the last step and always visible.
5. Honest about failures: show the misses next to the wins.
