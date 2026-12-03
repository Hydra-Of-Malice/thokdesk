# 0003: Negotiation runs on a deterministic price engine with owner-set bands

**Status:** accepted, 3 Dec 2026

## Context
In wholesale, prices vary by customer and by order size, and shops bargain ("100 carton lunga, 116 lagao"). LLM negotiators are documented to:
- over-concede;
- leak their limits;
- fall for claimed authority ("boss ne approve kiya hai").

In Dec 2023 a car dealership chatbot agreed to sell a $76,000 Tahoe for $1. Indian distributor margins are thin, roughly 5 to 12 percent, so one bad concession can wipe out the profit on an order.

## Decision
The price engine (`thokdesk.pricing`) owns every number:
1. **Reference price:** a valid customer-specific rate, then the best quantity slab, then the list price. Lines below the MOQ stay at the standard rate.
2. **Bands for a counter-ask:**
   - **AUTO:** at or above the reference. Accept.
   - **AGENT:** within a small policy band below the reference. Counter at the band edge, tied to a condition such as UPI on delivery or a full-case quantity.
   - **OWNER:** between the floor and the agent band. The owner decides with one tap, and the engine attaches a recommendation.
   - **REJECT:** below the floor or above MRP. Decline politely and counter at the slab price.
3. The floor (landed cost plus minimum margin) is **secret**. It never reaches a model or a message.
4. Every committed price is a signed `Offer` with an expiry. The commitment checker refuses any ₹ figure that isn't backed by one.

## Consequences
"100 cartons at ₹116 instead of ₹130" is declined automatically when ₹116 is below the floor, and the agent counters at the 100-carton slab. If the buyer comes back with ₹125, the owner gets a one-tap card.

Free-form haggling is deliberately out of scope. The language model only phrases what the engine decided.
