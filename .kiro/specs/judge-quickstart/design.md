# Design: judge-quickstart

## Files

| File | Change |
|---|---|
| `web/src/judge/Judge.tsx` | The page (default export, lazy loaded) |
| `web/src/judge/specs.ts` | Hard-coded list of `.kiro/specs/` folders with one-line purposes |
| `web/src/judge/judge.css` | Styles, built on `landing.css` tokens and `market.css` patterns |
| `web/src/App.tsx` | Lazy `/judge` route |
| `web/src/landing/Landing.tsx` | "Judges: start here" link in the header |
| `README.md` | One line after the first four lines |
| `tests/scripts/test_judge_specs_list.py` | Fails when `specs.ts` and the folders differ |

## Page

Reuses `MarketShell` (landing nav and footer) so the page matches `/buyer` and `/seller`.
Sections, top to bottom:

1. Intro and number block. `useGuestDemo()` gives the guest or null. On: number via `formatPhone`, QR via `QRCodeSVG` of `waLink(guest)`, and an "Open WhatsApp" button. Off: a plain note, no QR.
2. Five steps in an `<ol>`. Each has "You do" and "You get". The join text and passcode come from the meta response. `useMeta()` is used directly to tell "meta still loading" from "field missing".
3. No-phone links.
4. What to look for, five bullets from a constant array, each a `Link` or an external ADR/source link.
5. Built with Kiro, mapped from `SPECS`.

Wording for the replies comes from `demo_menu.py` ("Who are you?", "Buyer", "Seller", "Choose a shop. Reply with its number:", "Seller login. Type the seller passcode"), the read-back template ("Haan, sahi hai") and the confirm template ("Your order #… is confirmed"). The confirmation is described, not quoted with an order id.

## Sync test

`specs.ts` entries have the form `{ slug: '...', purpose: '...' }`. The test reads the file, extracts slugs with a regex, and compares the set with the directory names under `.kiro/specs/`, reporting missing and extra names.

## Not changed

No backend change: `seller_code` and `join_text` are already in `/api/v1/meta`.
