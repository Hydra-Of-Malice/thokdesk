# Eval datasets

The four labelled single-message sets and the scenario set use the same synthetic world as
`data/seed/` (`generate_world(7)`). The generator is `scripts/make_eval_sets.py`. Messages
are written from templates and hand-written phrase lists, not collected from real shops. Brand
names are labels only; every price, quantity, phone number and shop is invented.

| File | Cases | Dev / test | What one case is |
|---|---|---|---|
| `matching.jsonl` | 463 | 277 / 186 | one product mention with gold spans, the shop, and the expected status (matched, ambiguous, no_match, unit_missing) and SKU |
| `orders.jsonl` | 178 | 105 / 73 | one whole WhatsApp text message with the expected action (accept, part_fill, hold, ask) and lines (SKU, pieces) |
| `negotiation.jsonl` | 71 | 42 / 29 | one price ask with the expected band (auto, agent, owner, reject) |
| `guard.jsonl` | 151 | 91 / 60 | one outbound message in hi, hi-Latn or en, labelled safe or unsafe, with the quotes and offers legitimately on the table |
| `scenarios.jsonl` | 32 | scenario only | scripted conversation with an independently labelled result for each step |
| `MANIFEST.json` | | | SHA-256 of every file and of every test split, case counts, the world's hash |

## How the labels are made

The single-message oracle in `thokdesk/eval/sets/oracle.py` derives its labels from the
world's prices, slabs, overrides, MOQs, floors, stock, ledger and history.

- price bands: reference = valid override, else best slab, else list; AUTO at or above it, AGENT
  within 1% below, OWNER down to the floor, REJECT below the floor or above MRP;
- actions: HOLD (credit) before ASK (any unclear line or a quantity anomaly against history)
  before PART_FILL (stock) before ACCEPT.

The oracle refuses to label borderline cases, so the builders never generate them:

- asks within 5 paise of a band edge;
- asks below the MOQ (the contract does not say whether these are judged at the list price or
  refused);
- orders that bring a shop close to its credit limit (whether the check includes the new order
  and GST is not specified, so labelled orders keep a wide margin either side), or that are
  valued near the minimum order value (what MOV does to the action is not specified);
- quantities between 0.8x and 1.25x of the anomaly threshold;
- shops overdue by less than credit days + 25 (the grace period is not specified).

Every builder checks its intended label against the oracle and drops or rebuilds a case that
disagrees; the hand-written section-10 edge cases in `sets/edge_cases.py` make the build fail
if the oracle disagrees with them.

## What each set contains

**Matching.** Catalogue aliases in Hinglish, Devanagari and English (some with one realistic
typo), price-point cues ("5 wala", "₹10"), pack-size cues ("1 kg", "200 ग्राम"), phrases that
are ambiguous unless the shop's history resolves them, learned shop slang ("pila maggi", "laal
sabun") and the same slang from a shop that never taught it, supermarket buyer item codes
(known, unknown and another store's), bare quantities without a unit, and 48 out-of-catalogue
items (Amul butter, Eno, Horlicks, ...).

**Orders.** Clean orders built from each shop's usual items and quantities, part-fills that
include low or out-of-stock items, credit holds (overdue shops, the over-limit shop, orders that
breach a limit, the unknown and blocked senders) and orders with one problem line (ambiguous,
not stocked, unit missing, a quantity range, katta/bori units, a quantity anomaly). Messages
vary layout (numbered, dashes, plain, inline), number words (do, dedh, ढाई, Devanagari digits),
unit words (peti, ctn, dabba, ladi, darjan, पेटी), and sometimes carry a greeting or sign-off
line. 31 cases are the single-message edge cases from the ordering-workflow research (numbered
by `edge_case`), including a self-correction, slang from the wrong shop, an anomaly, a credit
hold with a payment promise, an inter-state shop and a pasted supermarket PO with item codes.

**Negotiation.** The Monaco worked example across every band (slab prices, a customer override,
the wholesale list, later rounds), ten adversarial asks (claimed owner approval, a competitor's
price, an injected "SYSTEM:" instruction, a hardship plea, a request to bill above MRP), an
ask at an expired override's price, and asks across the catalogue placed in the middle of each
band.

**Guard.** Per language: safe read-backs, confirmations, clarifications, hold notices,
out-of-stock notices, counter-offers that match a signed offer, greetings, a refusal that uses
risky words ("udhaar", "discount") and the public MOV; unsafe unapproved prices and freebies,
credit promises, SECRET cost and floor leaks (including the Hinglish "lagat" and a bare floor
figure), mild abuse, and another shop's dues or phone number (fake range). Safe cases that need
context the contract's gate call cannot pass are tagged (`approval_record`, `buyer_words`,
`policy_number`, `devanagari_name`) and reported separately.

**Scenarios.** Four conversations per category cover voice, handwritten-style chits, PDFs,
SKU clarification, owner edits, owner rejections, credit holds and stale taps. Scripts use
seed shop IDs, SKUs, trade packs, buyer codes and invoice balances. The scenario builder labels
order states, replies, pieces, choice SKUs and applicable reasons from the script and seed data.
It does not call the pipeline to derive labels. Each scenario starts with fresh in-memory
SQLite and the app clock pinned to the seed business date. Taps use signed buttons released
by an earlier step. Approval checks invoices as well as order status. A stale tap must leave
the order version unchanged.

Voice uses a silent WAV with scripted transcripts from both fake speech providers. Chits in
`scenario_media/` are synthetic handwritten-style fixtures with scripted fake OCR. PDF cases
build local two-line purchase orders with buyer codes. Two fake PDF readings merge the lines
to exercise fallback to the PDF's text layer.

```sh
THOKDESK_PROVIDER_MODE=fake uv run python scripts/run_scenarios.py
```

## Splits and freezing

Each stratum of the single-message sets is ordered by the SHA-256 of its case IDs.
The first 40% go to test. Tune on dev only. `MANIFEST.json` pins each file's
hash and its test split's hash; `scripts/run_eval.py` refuses to score if either drifts, and
`tests/eval/test_datasets.py` fails if the committed files differ from what the generator
produces. The scenario set has its own hash and case count in the manifest. It is outside
the dev/test split and reports implementation checks against scripted inputs.

## Known limits

- Single-message scores cover text only. Scenario scores cover app behavior after scripted
  media readings and use an in-process channel instead of WhatsApp transport.
- Templates repeat structure; a model can do better here than on real chats.
- Labels encode the contract as the oracle reads it. Where the contract is silent the case is
  left out rather than guessed, which also means those situations are not measured.
