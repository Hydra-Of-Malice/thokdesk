---
inclusion: always
---

# Product: ThokDesk

ThokDesk is a WhatsApp order desk for Indian FMCG distributors, built for Infer-a-Thon Track 1 (Superlinked x Geek Room). थोक (thok) means wholesale.

Kirana shops send orders as Hinglish and Hindi texts, Hindi voice notes, photos of handwritten chits and PDF purchase orders. The desk turns each into a typed, priced order draft from the distributor's own rate card, checks credit, stock and minimum-order rules, asks the shop when it is unsure, and books nothing until the owner approves.

## Users

- Infer-a-Thon judges: they open the landing page and the live demo for a minute or two and must see the mechanism quickly.
- A distributor owner and clerk (the real user): they approve WhatsApp orders, check credit and stock, and answer price asks.

## Principles

1. Show the mechanism, do not describe it: a real message becoming a priced order.
2. Numbers come from rules, never from a model, and the interface says where each number came from.
3. Unsure means ask; abstention is a feature, not a failure.
4. The owner's tap is the last step and always visible.
5. Honest about failures: show the misses next to the wins.

## Hard rules for any change

- No customers, testimonials, pricing or deployment claims exist. Do not invent them.
- Demo data is synthetic and must be labelled as such where a visitor could mistake it for real.
- Every number shown comes from the API or a saved evaluation run in `eval/runs/`.
- Phone numbers are personal data: audit entries carry `hash_id(number)`, never the number.

Full text: #[[file:PRODUCT.md]]. Visual rules: #[[file:DESIGN.md]].
