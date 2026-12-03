# Architecture decision records

Short records of the decisions that shape ThokDesk. Each one lists the context, the decision, and its consequences.

| # | Decision |
|---|---|
| [0001](0001-models-never-decide-numbers.md) | Language models never choose a SKU, a quantity or a price |
| [0002](0002-sarvam-for-language-sie-for-decisions.md) | Sarvam handles listening and speaking; SIE handles reading, matching, deciding and guarding |
| [0003](0003-deterministic-price-engine.md) | Negotiation runs on a deterministic price engine with owner-set bands |
| [0004](0004-commitment-checker-before-guard.md) | Every outbound message passes a commitment checker and then a guard model, failing closed |
| [0005](0005-official-whatsapp-cloud-api.md) | Use the official WhatsApp Cloud API directly; no unofficial libraries |
| [0006](0006-apache-2-licence.md) | Apache-2.0 licence |
| [0007](0007-abstain-instead-of-guess.md) | Abstain and ask when confidence is low; read back every order before it counts |
