---
inclusion: fileMatch
fileMatchPattern: ["src/thokdesk/pricing/**", "src/thokdesk/rules/**", "src/thokdesk/replies/**", "src/thokdesk/orders/**"]
---

# Order rules: what code in pricing, rules, replies and orders must keep true

1. **Models never decide numbers.** A language model may propose which words are products. Quantities come from the deterministic parser, prices from the price engine, credit and stock decisions from the rules engine. Never let model output set a quantity, a price or an action. #[[file:docs/adr/0001-models-never-decide-numbers.md]] #[[file:docs/adr/0003-deterministic-price-engine.md]]
2. **Unsure means ask.** A line below the calibrated threshold, or with two packs that fit, becomes a question to the shop with the options as buttons. Never pick one. #[[file:docs/adr/0007-abstain-instead-of-guess.md]]
3. **No promise without a record.** Every outgoing message passes the commitment checker (every ₹ figure, quantity and promise must trace to an approved record) and then the guard model. Both fail closed: a held reply is never sent. New reply text that mentions a figure must register it as an allowance, never bypass the gate. #[[file:docs/adr/0004-commitment-checker-before-guard.md]]
4. **The owner taps last.** An order is booked only by the owner's approval, which rechecks credit in the same transaction and writes the hash-chained audit log. Do not add a path that books, invoices or sends money-related promises without that tap.

Money is integer paise. Format it with `thokdesk.pricing.format_inr`; never with floats.
