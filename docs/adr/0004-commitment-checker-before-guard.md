# 0004: A commitment checker, then a guard model, on every outbound message, failing closed

**Status:** accepted, 3 Dec 2026

## Context
We want a guard model to check every message to a shop before it goes out. Guard models classify content safety: violence, PII, jailbreaks. They do not catch "this reply promises ₹125 nobody approved" or "udhaar pe bhej denge". SIE's own guardrails study (Sep 2026) found that no guard arm was a useful prompt-injection screen. No guard model has published Hindi or Hinglish numbers.

## Decision
`replies.OutboundGate.release()` runs in this order:
1. **Kill switch.** If it's on, nothing goes out.
2. **Commitment checker** (deterministic). Every ₹ amount, quantity and product in the text must trace to the order, a quote, a verified signed offer, or an explicitly passed ledger figure. Promise phrases without an approval record are violations, and so are secret words such as cost, margin or floor.
3. **Guard model** (SIE Qwen3Guard-Gen-4B). Content safety in the buyer's language. If the guard errors, the message is held: fail closed.

A blocked message is never sent. It goes to the owner's queue with the reason.

## Consequences
- The guard is necessary but not sufficient, and the checker carries the commitment risk.
- We measure false blocks and false passes per script (English, Devanagari, Roman Hinglish) on our own test set, because no published Hindi numbers exist.
