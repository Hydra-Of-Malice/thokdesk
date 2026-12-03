# 0001: Language models never choose a SKU, a quantity or a price

**Status:** accepted, 3 Dec 2026

## Context
An order desk fails expensively when it gets a number wrong. Shipping 10 cases instead of 2, the wrong pack size, or a price nobody approved all cost real money. LLMs are good at reading messy Hinglish, but they are known to:
- hallucinate numbers;
- convert spoken Hindi numbers inconsistently. Another Infer-a-Thon entry measured an SIE speech model getting the quantity right in only 11 of 24 real voice notes;
- concede prices under pressure.

## Decision
Models may only:
- transcribe and read (speech, OCR);
- propose text spans: which words are the product, which words are the quantity;
- phrase replies from structured facts;
- score similarity (embeddings, reranker);
- classify safety (guard).

Deterministic code then does the rest:
- `parsing` converts quantity text to numbers;
- `matching` picks the SKU, using calibrated features;
- `pricing` sets every price;
- `rules` makes the accept / part-fill / hold / ask call.

## Consequences
- Every number in an outbound message can be traced to code and checked (see [0004](0004-commitment-checker-before-guard.md)).
- We had to write our own Hinglish quantity parser, because no existing library handles "dedh peti" or "12 wala box".
- Extraction quality depends partly on span proposals. When the rule-based and LLM readings disagree, the agent asks.
