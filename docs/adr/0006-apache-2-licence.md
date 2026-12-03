# 0006: Apache-2.0 licence

**Status:** accepted, 3 Dec 2026

## Context
The hackathon requires a public repository under MIT or Apache-2.0, and Superlinked may republish winning projects. The Superlinked cookbook and SIE are both Apache-2.0. Some patterns, such as catalogue matching, may borrow from them.

## Decision
License ThokDesk under Apache-2.0. Keep third-party attributions in `THIRD_PARTY_NOTICES.md`.

Do not vendor any of the following:
- GPL, AGPL or LGPL code (ERPNext, Odoo, Zingg);
- unlicensed repositories;
- share-alike or non-commercial data (scraped Kaggle catalogues, Open Food Facts, Dakshina).

## Consequences
- Every catalogue entry, price, customer and message in `data/seed` is synthetic. We built it ourselves.
- ERPNext and Tally appear only through mock exports, never as copied code.
