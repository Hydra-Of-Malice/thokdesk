# 0007: Abstain and ask when unsure; read back every order before it counts

**Status:** accepted, 3 Dec 2026

## Context
The distributor's biggest fear is a false order: goods dispatched that nobody asked for, or the wrong pack. Published accuracy on Indian inputs is modest:
- handwritten Hindi OCR peaks around 83 percent word accuracy;
- romanised language detection is around 80 percent;
- code-mixed speech has no reliable recent numbers.

## Decision
1. **Calibrated abstention.** Each matched line carries a calibrated probability. A line is accepted only above a threshold chosen on a labelled dev set, so that the error rate among accepted lines stays at or below the target (risk control). Otherwise the result is AMBIGUOUS or NO_MATCH, and the agent asks, using buttons where it can.
2. **Disagreement means ask.** If two transcripts of a voice note, or the rule-based and LLM readings, disagree on a product or quantity, the agent asks and quotes the phrase it heard.
3. **Read-back.** Every order goes back to the shop as a numbered summary with Yes / Change / Cancel buttons before it moves on.
4. **Owner approval.** Nothing that commits money is final until the owner approves it.

The order lifecycle is:

> RECEIVED → (NEEDS_CLARIFICATION →) AWAITING_CUSTOMER_CONFIRMATION → AWAITING_OWNER_APPROVAL → APPROVED

## Consequences
- The agent sometimes asks a question a human clerk wouldn't. We report that cost honestly as coverage alongside accuracy (risk–coverage curve).
- No order skips the owner. One-tap approval from WhatsApp or the console queue (with keyboard shortcuts) keeps the owner from becoming a bottleneck.
