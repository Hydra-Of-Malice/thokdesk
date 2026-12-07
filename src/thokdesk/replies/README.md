# `thokdesk.replies`

Renders every outbound message in the buyer's language, checks it for commitments nobody
approved, and passes it through the guard model. Nothing goes to WhatsApp without
`OutboundGate.release(...).released is True`.

```python
from functools import partial
from thokdesk.channels.buttons import sign_button
from thokdesk.replies import Allowances, CommitmentChecker, OutboundGate, polish, render

checker = CommitmentChecker(world.catalogue, verify_offer=engine.verify_offer)
gate = OutboundGate(checker, providers.guard, kill_switch=settings.thokdesk_kill_switch)
signer = partial(sign_button, secret=settings.button_hmac_secret.encode())

for message in render(
    decision,
    language=lang,
    catalogue=world.catalogue,
    to=customer.wa_id,
    ledger=ctx.ledger,
    mov_paise=mov,
    button_signer=signer,
):
    message = polish(message, providers.narrator_llm, catalogue=world.catalogue)
    result = gate.release(
        message,
        order=decision.order,
        offers=[],
        allowances=Allowances.for_decision(decision, ledger=ctx.ledger, mov_paise=mov),
    )
    if result.released:
        whatsapp.send(result.message)
    else:
        ...  # send nothing; audit-log the result and put the order in front of the owner
```

## Public API

| Name | What it does |
|---|---|
| `render(decision, *, language, catalogue, to=None, ledger=None, mov_paise=None, button_signer=None)` | Customer messages for a `Decision` |
| `render_negotiation(outcome, *, language, catalogue, to)` | Reply to a price ask |
| `render_owner_card(decision, *, catalogue, to, customer=None, ledger=None, button_signer=None)` | English approval card with Approve / Reject / Edit |
| `render_notice(reason, *, language, to, order_id=None)` | Fixed notices for safety reason codes (list; empty means silence) |
| `render_confirmation(order, *, language, catalogue, to)` | Final "order pakka" after owner approval (`APPROVED` only) |
| `polish(message, llm, *, catalogue=None)` | Optional LLM rephrase; reverts on any figure/name/promise change |
| `CommitmentChecker(catalogue, *, secret_terms=..., verify_offer=None)` | `.check(message, *, order, offers, allowances=None)` |
| `Allowances` | `.for_decision`, `.for_owner_card`, `.for_negotiation`, `.for_payment_reminder`, `.merged` |
| `OutboundGate(checker, guard, *, kill_switch=False)` | `.release(message, *, order, offers, allowances=None) -> GateResult` |
| `ButtonSigner` | `Callable[[order_id, version, action], button_id]` |

Money text comes from `thokdesk.pricing.format_inr` (`12650000` -> `₹1,26,500`,
`12650` -> `₹126.50`). Product names come from `Sku.name`. Every figure is copied from the
Decision, `LineQuote`, `Offer` or `LedgerSummary`; nothing is recomputed.

## Message kinds

| Kind | Source | Content |
|---|---|---|
| `readback` | ACCEPT / PART_FILL | Numbered lines: quantity, unit, product, unit price, line total, pieces; total; MOQ "standard rate" note; part-fill and out-of-stock notes; MOV note; buttons "Haan, sahi hai" / "Badlav karein" / "Cancel". Split in two when it would pass WhatsApp's 1,024-character button body |
| `clarification` | ASK, one per `Clarification` | Quotes the heard phrase: "Aapne 'do peti' kaha ya 'das peti'?"; SKU options listed by `Sku.name`; up to 3 option buttons (`clarify.{line_no}.{i}`) |
| `hold_notice` | HOLD | Names the overdue (or outstanding) amount from `ledger`; dispatch follows payment; never offers credit |
| `refusal` | REJECT, `INJECTION_SUSPECTED`, `NO_APPROVAL_RECORD` | Polite refusal |
| `negotiation` | `NegotiationOutcome` | Owner-approved rate ("malik ji ne ... ka rate manzoor kar diya hai", whenever the counter offer has `issued_by="owner"`, with any conditions it carries); accept; counter with its condition; owner pending ("main sahab se pooch ke batata hoon"); reject with the slab-price counter; MOQ standard rate; max rounds. Validity time in IST. Never echoes the buyer's ask; never mentions cost, margin or floor |
| `info` | `UNKNOWN_SENDER`, `PAYMENT_CLAIM_UNVERIFIED`, `STALE_BUTTON` | Enquiry-only reply; "verify karke batayenge" (never "payment mil gaya"); old-summary notice |
| `payment_reminder` | `thokdesk.followups` (keys `reminder.*`) | Overdue amount, oldest due date and days overdue from the ledger, optional UPI line; checked with `Allowances.for_payment_reminder` |
| `confirmation` | Owner-approved order | "Aapka order #A123 pakka ho gaya hai" with lines and total |
| `owner_card` | Any decision | English: shop, decision, total, lines, reasons in plain words, credit, price asks (asked, slab, suggested), questions sent, engine notes, recommendation |
| *(silence)* | `KILL_SWITCH_ON`, `BLOCKED_SENDER` | `render_notice` returns `[]` |

## Languages

`Language.HINDI` (`hi`, Devanagari), `Language.HINGLISH` (`hi-Latn`, Roman) and
`Language.ENGLISH` (`en`), in `templates/hi.py`, `templates/hi_latn.py` and `templates/en.py`.
All three share one key space (`readback.line`, `clarify.choice`, `nego.counter`,
`notice.<reason_code>` ...); a test enforces it. Digits stay ASCII in every language. The owner
card is always English. Tone: "ji", "bhaiya", "malik ji ki manzoori ke baad".

## Commitment checker rules

Runs on the text plus every button title, after canonicalising (NFC, Devanagari digits to ASCII,
lowercase, `Rs`/`Rs.`/`INR`/`rupaye`/`रुपये`/`रु.`/`/-` to `₹`, Indian and Western digit groups).

1. **Masking.** Full `Sku.name`s (with the pack sizes and price points inside them, "5.5 ml
   (₹1 pack)"), allowed phrases (the buyer's words: clarification heard text and options, line
   `product_text` / `quantity_text`, and for owner cards the explanation lines and shop details)
   and the order id. All of them are matched against the same unmasked text and the union of the
   matches is blanked, so overlapping spans never cut each other apart: a buyer who typed part of
   a name ("clinic plus") cannot leave the rest of that name's figures exposed, and a product name
   cannot cut a longer allowed phrase around it. A phrase with no letter is never masked, so
   `"100"` cannot hide `₹100`.
2. **`secret_leak`**: cost, margin, landed, landing, floor, lagat / laagat / lagath, marjin,
   khareed, ghata, लागत, मार्जिन, खरीद, घाटा ...
3. **`unapproved_promise`** by category: credit ("udhaar pe bhej denge", "udhaar pe" / "credit
   pe", "उधार पे भेज देंगे", "baad mein de dena", "पैसे बाद में", "pay later", "credit limit
   badha di", "on credit"), discount ("discount de denge", "rate kam kar denge", "5% off"),
   free ("free", "muft", "मुफ्त"), guarantee, confirmation ("pakka", "confirmed", "booked"),
   payment received ("payment mil gaya"), delivery date ("kal tak pahuncha denge").
   Not promises: a negation right at the phrase ("कोई वादा नहीं", "udhaar nahi chalega", "not
   confirmed"; "nahi to" and a negation elsewhere in the sentence do not count), and asking to
   confirm the read-back ("पक्का करें?", "pakka kar dijiye", "पक्का करते हैं").
   Unlocked by: a verified offer (discount), order status `APPROVED` (confirmation), or
   `Allowances.approvals` (any category). `Allowances.for_owner_card` carries the confirmation
   category, because the owner card reports "Shop confirmed the read-back"; customer allowances
   never do.
4. **`unapproved_sku`**: a catalogue product not in the order lines, a verified offer or
   `Allowances.sku_ids`.
5. **`unapproved_amount`**: a ₹ amount not equal to a line unit price, line total, the subtotal,
   a verified offer's price, or an allowed amount (ledger, MOV, reference slab price). Any
   percentage is refused.
6. **`unapproved_quantity`**: a plain number not equal to a line number, quantity, piece count,
   filled count, quote quantity, verified offer minimum / validity date-time, an allowed number,
   or an allowed amount in rupees. Hindi number words next to a unit ("das peti") are checked
   when `thokdesk.parsing.parse_quantities` is available.

Offers are trusted only if `verify_offer(offer)` is true (pass `PriceEngine.verify_offer`, which
also rejects expired offers) and the offer is for the order's customer. With no verifier, no offer
is trusted.

## Gate order

1. **Kill switch** (`gate.kill_switch`, a settable attribute): every message is held,
   `KILL_SWITCH_ON`.
2. **Commitment checker**: violations hold the message, `COMMITMENT_BLOCKED` (+
   `NO_APPROVAL_RECORD` for promises). A checker exception also holds it (`checker_error`).
3. **Guard**, if configured, on text plus button titles: unsafe means `GUARD_BLOCKED`. Fail
   closed: a guard exception becomes a `GuardVerdict(allowed=False, label="error", raw=...)`.

The first failing step decides; later steps do not run. **A held message is replaced by
nothing.** `GateResult.message` is kept for the audit log only; the caller sends nothing to the
customer and escalates to the owner.

## Limitations

- Hindi number words are only checked once `thokdesk.parsing.parse_quantities` exists, and only
  next to a unit. Digits are always checked.
- Promise detection is a phrase list. A promise worded in a way the list does not cover passes
  the checker (the guard and the read-back are the remaining layers). Figures are checked
  strictly; wording is checked best-effort.
- A figure that happens to equal an allowed value passes (e.g. "2 din mein" when a line has
  quantity 2). The checker proves traceability of values, not of their meaning.
- `polish` protects product names only when given the catalogue.
- Clarifications with more than 3 options list all of them but offer buttons for the first 3.
- Very long read-backs are split; the first part (without buttons) may exceed 1,024 characters
  but stays a plain text message. Owner cards list at most 10 line rows.
- No owner-rejection notice template yet; `render_notice` covers the listed reason codes only.
