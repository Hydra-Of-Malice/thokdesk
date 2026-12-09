# Requirements: judge-quickstart

## Background

Infer-a-Thon judges have about 90 seconds. The WhatsApp walkthrough is spread over the landing
page, `/buyer`, `/seller` and `/demo`. This feature adds one page, `/judge`, that gives the
number, a QR code, the five steps with the reply to expect at each, the no-phone links, what to
look for, and the specs Kiro produced. Every figure on the page comes from `GET /api/v1/meta`;
when a value is missing the page says so. Step wording is taken from
`src/thokdesk/app/demo_menu.py`, `src/thokdesk/app/guests.py` and the reply templates.

## Requirements

**REQ-1 WhatsApp number and QR code**
WHEN the meta response has `guest_demo.enabled` true and a `number`, THE SYSTEM SHALL show the number formatted by `formatPhone` and a QR code whose link is `waLink(guest)`, which opens WhatsApp with `join_text` prefilled.

**REQ-2 Guest demo off**
WHEN the guest demo is off or has no number, THE SYSTEM SHALL show no number or QR code, SHALL say that the WhatsApp demo is off, and SHALL still show the no-phone links.

**REQ-3 Five steps**
WHEN the page renders, THE SYSTEM SHALL list five numbered steps, each with the action to take and the reply to expect: send the join text and get "Who are you?" with Buyer and Seller buttons; tap Buyer, pick shop 1 and send "1 x 2, 3 x 1"; the priced read-back and the "Haan, sahi hai" button; send EXIT, tap Seller and type the passcode; approve the card and the buyer side gets the confirmation.

**REQ-4 Join text from the API**
WHEN the guest demo is on, THE SYSTEM SHALL use `guest_demo.join_text` as the text to send in step 1, and WHEN it is off, THE SYSTEM SHALL say that the join text is not available.

**REQ-5 Passcode from the API**
WHEN `guest_demo.seller_code` is present, THE SYSTEM SHALL show it in step 4, and WHEN it is missing, THE SYSTEM SHALL say the passcode is not available from the API. THE SYSTEM SHALL NOT hard-code a passcode.

**REQ-6 No invented figures**
THE SYSTEM SHALL show no price, count, percentage or result on the page except values read from the meta response, and the example order "1 x 2, 3 x 1" as typed text.

**REQ-7 No-phone links**
WHEN the page renders, THE SYSTEM SHALL show links to `/demo`, `/buyer`, `/seller` and `/brief`.

**REQ-8 What to look for**
WHEN the page renders, THE SYSTEM SHALL list five bullets (asks instead of guessing, prices from the engine not the model, seller approval before booking, guard and commitment checker on every reply, hash-chained audit log), each with a link to where it is visible, and each worded only with claims the README already makes.

**REQ-9 Built with Kiro**
WHEN the page renders, THE SYSTEM SHALL show a "Built with Kiro" box listing every folder in `.kiro/specs/` with a one-line purpose.

**REQ-10 List stays in sync**
WHEN a folder is added to or removed from `.kiro/specs/` without updating `web/src/judge/specs.ts`, THE SYSTEM SHALL fail a Python test in `tests/`.

**REQ-11 Route**
WHEN a visitor opens `/judge`, THE SYSTEM SHALL render the page through a lazy React Router route in `web/src/App.tsx`.

**REQ-12 Entry points**
THE SYSTEM SHALL show a "Judges: start here" link to `/judge` in the landing header and one line linking to it in `README.md` below the first four lines.

**REQ-13 Demo label**
WHEN the page renders, THE SYSTEM SHALL state that the shops, prices and orders in the demo are synthetic.

**REQ-14 Wording and dependencies**
THE SYSTEM SHALL NOT use the word "password" in any text the backend sends to WhatsApp, and SHALL add no npm or Python dependency.
