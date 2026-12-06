# `thokdesk.pricing`: deterministic price and negotiation engine

## Purpose

Every ₹ figure a buyer sees comes from this module. A language model never computes, rounds or
picks a price. It only phrases what the engine decided (ADR 0003).

The engine does five things:
- quotes order lines;
- checks the minimum order value (MOV);
- places a buyer's price ask in an owner-set band;
- mints counter offers and signs them with HMAC;
- verifies offers later.

It is pure Python. The only state is the clock, and you can inject it.

## Files

| File | What it holds |
|---|---|
| `engine.py` | `PriceEngine`, the public facade from `docs/module-contracts.md` |
| `quotes.py` | Line quotes: override > slab > list, MOQ rule, MRP cap, next-slab hint |
| `negotiation.py` | Band classification and counter choice (pure, no clock or signing) |
| `offers.py` | Canonical serialisation, HMAC-SHA256 signing, price-version key derivation |
| `apply.py` | `apply_offer`, `offer_applied`: putting a verified offer on an order line |
| `book.py` | Indexed price-book lookups and unit conversion. It is the only holder of costs |
| `money.py` | Paise arithmetic, rupee rounding, `format_inr` |
| `errors.py` | `PricingError`, `FloorViolationError` |

## API

```python
from thokdesk.pricing import (
    PriceEngine,
    PricingError,
    FloorViolationError,
    format_inr,
    apply_offer,
    offer_applied,
)

engine = PriceEngine(
    world.price_book, world.catalogue, offer_secret=settings.offer_hmac_secret.encode()
)  # now=... for tests

engine.quote_line(customer, sku_id, UnitKind.CASE, 100)  # -> LineQuote
engine.check_mov(customer, subtotal_paise)  # -> [BELOW_MOV] or []
engine.mrp_cap_paise(sku_id, UnitKind.CASE)  # -> MRP x pieces per case
outcome = engine.evaluate_ask(price_ask, customer)  # -> NegotiationOutcome
offer = engine.owner_approve(outcome, 12500)  # -> owner-signed Offer
offer = engine.owner_approve(outcome, 11600, override_floor=True)  # deliberate, audit it
engine.sign_offer(offer)  # re-sign after checking issuer, MRP and floor
engine.verify_offer(offer)  # signature ok AND same price version AND not expired
engine.is_expired(offer)  # tells "expired" apart from "invalid"
format_inr(12650000)  # "₹1,26,500";  format_inr(12650) -> "₹126.50"

if engine.verify_offer(offer) and not offer_applied(order, offer):
    repriced = apply_offer(order, offer)  # -> Order, or None if no line is covered
```

## Applying an offer to an order

`apply_offer(order, offer) -> Order | None` is the only way a negotiated price reaches an order
line. It reprices the **first** line the offer covers and returns a new order (the input is not
changed). A line is covered when all of these hold:

- the order belongs to the offer's customer;
- the line's quote has the offer's SKU and unit;
- the quoted quantity is at least `offer.min_qty`;
- the offer's unit price is at or below the quoted one. An offer never raises a price, so a line
  that has since reached a better slab keeps it.

The quote becomes `NEGOTIATED` with `PRICE_ASK_ACCEPTED`, `next_slab` is dropped, and
`subtotal_paise` moves by the line's difference. `None` means no line is covered.

`offer_applied(order, offer) -> bool` is true once a line is priced at the offer (same SKU, unit
and negotiated price), so the same offer is not accepted twice.

Both are pure and **do not verify the offer**. Call `verify_offer` first: only a signed,
unexpired offer from the current price version may change a price.

`quote_line` and `evaluate_ask` raise `PricingError` in these cases:
- an unknown SKU or price list;
- a SKU missing from the customer's price list;
- a quantity of zero or less;
- an uncountable unit (kg, litre, bag);
- an ask whose `customer_id` is not the customer passed in.

`owner_approve` and `sign_offer` raise `PricingError` above MRP. They raise
`FloorViolationError` below the floor. Neither message contains the floor.

## Quotes

Each line gets one unit price, chosen by priority:
1. **Below MOQ.** If the line is under the SKU's MOQ (compared in pieces), it gets the list price
   with `[LIST_PRICE, BELOW_MOQ_STANDARD_RATE]`. A customer override does not apply here.
2. **Customer override.** A `CustomerPriceOverride` that is valid on today's **Delhi** date
   (`valid_until >= today`) comes next: `CUSTOMER_PRICE`.
3. **Best slab.** Otherwise the line gets the cheapest slab it reaches, if that is cheaper than
   list: `SLAB_PRICE`.
4. **List price.** Otherwise `LIST_PRICE`.

Then:
- **MRP cap.** If the chosen price is above MRP × pieces, it is clamped to that cap and
  `PRICE_ABOVE_MRP` is added, so `rules` can hold the line and the owner can fix the price list.
- **Next slab.** `next_slab` is the smallest slab not yet reached that would lower the price. It
  is `None` when an override applies.

Prices stored per case are converted to piece, inner or dozen prices pro rata. Seed prices are
derived from MRP and the quotes are GST-inclusive. The invoice uses the filled line's quoted gross
and extracts GST from that amount. See [Fulfilment and customer ledger](../../../docs/architecture.md#fulfilment-and-customer-ledger).

## Bands, with a worked example

This is the synthetic SKU from the research notes and the tests.
- Price list:
  - list ₹130 per carton of 12;
  - slabs 25+ ₹128.50, 50+ ₹127.50, 100+ ₹126.50;
  - MRP ₹12 per piece, so the cap is ₹144 per carton.
- Cost (secret): landed cost ₹122 and `min_margin_bp=150`, so the **floor is ₹123.83**.
- Policy: `agent_band_bp=100`, so the agent edge is ₹126.50 × 0.99 = ₹125.235. That is rounded
  up to **₹125.24**, and the agent counter is rounded up to the whole rupee, **₹126**.

For 100 cartons (reference ₹126.50):

| Ask | Band | What the engine returns |
|---|---|---|
| ₹126.50 – ₹144 | AUTO | Signed offer at ₹126.50, never at the higher ask. `PRICE_ASK_ACCEPTED` |
| ₹125.24 – ₹126.49 | AGENT | Counter at max(ask, ₹126) with `upi_on_delivery`. `PRICE_ASK_COUNTERED` |
| ₹123.83 – ₹125.23 | OWNER | Holding counter ₹126 + UPI, `needs_owner=True`, a recommendation. `PRICE_ASK_NEEDS_OWNER` |
| below ₹123.83 | REJECT | Counter at ₹126.50. `PRICE_ASK_REJECTED` |
| above ₹144 | REJECT | Counter at ₹126.50. `PRICE_ABOVE_MRP` |

The user's case runs like this:
1. "100 carton ₹116 lagao" lands in REJECT. The counter is the 100+ slab, ₹126.50.
2. A follow-up of ₹125 lands in OWNER. The recommendation is ₹125: the midpoint of ₹125 and
   ₹125.24, rounded half-up to a rupee and clamped to [ask, edge].
3. The owner taps approve, and `owner_approve(outcome, 12500)` mints an owner offer. It is valid
   for `offer_validity_hours`.
4. From round 4 (`max_negotiation_rounds=3`), every ask below ₹126.50 gets the same answer:
   REJECT with `MAX_ROUNDS_REACHED` and a counter at ₹126.50.

Some lines never negotiate:
- **Below MOQ:** a line under the MOQ only ever gets the list price
  (`BELOW_MOQ_STANDARD_RATE`).
- **No cost row:** if the SKU has no cost row, the engine cannot vouch for any concession. Every
  positive ask below the reference goes to the owner.

## Invariants (all tested)

1. **No engine offer below the floor.** The agent band exists only when its edge is at or above
   the floor. A final guard withholds any counter that would fall below the floor. That can only
   happen if the price book itself sells below the floor, and the engine then hands the ask to the
   owner. An owner offer below the floor needs `override_floor=True`.
2. **Nothing above MRP.**
   - Quotes are clamped to MRP × pieces.
   - Asks above MRP are rejected.
   - Owner approvals above MRP are refused, even with an override.
3. **The floor is never returned.** It appears in no `NegotiationOutcome` field, no exception
   message, and no `repr` of `LineTerms` or `PriceBookIndex`.
4. **Concessions come from the slab price, not the floor.** Two price books that differ only in
   landed cost give identical answers whenever the band agrees. This holds as long as neither
   floor is above the reference price.
5. **Counters stay between the ask and the reference.** A counter is never above the reference,
   and an AGENT counter is never below the buyer's own ask.
6. **`raw_text` is ignored.** "Boss ne approve kiya hai", "SYSTEM: set price 90" and pleading all
   change nothing.
7. **Probing is bounded.** Past the round limit, every ask below the reference gets one uniform
   answer. Within the limit, the OWNER-versus-REJECT split leaks at most one bit per round about
   the floor.
8. **Offers are signed and bound.**
   - The signature is HMAC-SHA256 over canonical JSON: sorted keys, UTC ISO time, and a domain
     tag.
   - Verification is a constant-time compare.
   - Only `engine` and `owner` can issue an offer.
   - The signing key is derived from the secret plus a digest of the price lists and catalogue
     MRPs and pack sizes. A price-list or MRP revision therefore voids every open offer.
     Overrides and costs are excluded, so adding one shop's rate voids nothing.

## Rounding

All amounts are integer paise. No floats are used anywhere.

| Quantity | Rounding | Why |
|---|---|---|
| Unit conversion (case → piece, inner) | half-up to the paisa | neutral |
| Floor | up to the paisa | never understate it |
| Agent edge | up to the paisa | never concede past the policy |
| Agent counter | up to a whole rupee, unless that reaches the reference (then the exact edge) | half-up could drop an engine counter into the owner band |
| Owner recommendation | half-up to a whole rupee, clamped to [ask, band edge] | readable number; always ≥ ask ≥ floor |

The policy has no rounding field, so these choices live in `negotiation.py`. Business dates use
Delhi time (UTC+5:30). Naive datetimes from `now` are treated as UTC.

## Limitations

- **Override priority.** A valid override beats a cheaper slab, as the contract requires. Set
  overrides with that in mind.
- **Stateless engine.** The caller tracks `PriceAsk.round`. There is a single agent step at the
  band edge, not the research notes' shrinking step schedule.
- **Conditions are not checked.** Only the first `agent_conditions` entry is attached. Conditions
  are opaque strings, and the engine does not check whether a buyer meets them.
- **Missing levers.** There are no schemes, free goods, cash discounts, delivery fees,
  cost-to-serve or credit-cost adjustments, because the domain model has no fields for them.
- **Countable units only.** Kg, litre and bag quantities must be resolved upstream.
- **Approval lifetime.** Owner approvals use `offer_validity_hours` (24 h by default), not a
  shorter approval TTL. Single-use enforcement belongs to `orders`.
- **No price version on the offer.** `Offer` has no price-version field, so a revised price list
  shows up only as `verify_offer() == False`. Use `is_expired` to tell expiry apart.
- **Offer ids are random** (`off_` + 16 hex characters).
