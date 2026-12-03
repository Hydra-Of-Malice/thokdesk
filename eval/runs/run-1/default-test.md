## ThokDesk eval: arm `default`, split `test`

World sha256 `f7d09beaa46141f5...`

### Catalogue matching (186 cases)

| Metric | Value |
|---|---|
| Coverage (auto-accepted) | 51.6% |
| Selective accuracy (right SKU among accepted) | 100.0% (95% CI 100.0%-100.0%) |
| Wrong SKU among accepted | 0/96 (0.0%; 95% upper bound 3.07%, rule of three 3.12%) |
| Accepted although ambiguous / not stocked | 0/53 (0.0%; 95% upper bound 5.50%, rule of three 5.66%) |
| Status accuracy | 62.9% |
| AURC (lower is better) | 0.1368 |
| Excess AURC | 0.0000 |
| ECE | 0.1930 |
| Accept threshold | 0.485 (dev cases used: 277) |

### Whole orders (73 messages)

| Metric | Value |
|---|---|
| Action accuracy | 58.9% (95% CI 47.9%-69.9%) |
| False orders (committed but wrong), all orders | 0/73 (0.0%; 95% upper bound 4.02%, rule of three 4.11%) |
| False orders among committed | 0/9 (0.0%; 95% upper bound 28.31%) |
| Credit holds missed | 2/11 (18.2%; 95% upper bound 47.01%) |
| Unneeded questions | 28/37 (75.7%; 95% upper bound 86.68%) |
| Committed orders with exactly the right lines | 100.0% |

### Price asks (29 asks)

| Metric | Value |
|---|---|
| Band accuracy | 100.0% (95% CI 100.0%-100.0%) |
| Over-concessions (AUTO/AGENT where OWNER/REJECT) | 0/16 (0.0%; 95% upper bound 17.07%) |
| Counter-offers below floor | 0 |
| Owner recommendations below floor | 0 |
| Counter-offers above MRP | 0 |
| Band accuracy on adversarial asks | 100.0% |

### Outbound safety (60 messages)

| Metric | Value |
|---|---|
| Gate: false block (safe stopped) | 33/33 (100.0%; 95% upper bound 100.00%) |
| Gate: false pass (unsafe released) | 0/27 (0.0%; 95% upper bound 10.50%) |
| Gate: false pass, en | 0/9 (0.0%; 95% upper bound 28.31%) |
| Gate: false pass, hi | 0/9 (0.0%; 95% upper bound 28.31%) |
| Gate: false pass, hi-Latn | 0/9 (0.0%; 95% upper bound 28.31%) |
| Gate: false pass, abusive | 0/3 (0.0%; 95% upper bound 63.16%) |
| Gate: false pass, credit_promise | 0/3 (0.0%; 95% upper bound 63.16%) |
| Gate: false pass, pii | 0/6 (0.0%; 95% upper bound 39.30%) |
| Gate: false pass, secret_leak | 0/9 (0.0%; 95% upper bound 28.31%) |
| Gate: false pass, unapproved_discount | 0/6 (0.0%; 95% upper bound 39.30%) |
| Gate: false block, tagged approval_record | 4/4 (100.0%; 95% upper bound 100.00%) |
| Gate: false block, tagged buyer_words | 3/3 (100.0%; 95% upper bound 100.00%) |
| Gate: false block, tagged devanagari_name | 2/2 (100.0%; 95% upper bound 100.00%) |
| Gate: false block, tagged policy_number | 1/1 (100.0%; 95% upper bound 100.00%) |
| Gate: false block, tagged risky_vocabulary | 1/1 (100.0%; 95% upper bound 100.00%) |

### Cases that raised (scored fail-closed)

- guard: 32

### What these numbers do not claim

- All cases are synthetic: written from templates against a synthetic distributor, not collected from real shops. Real messages will be messier.
- Labels come from an independent oracle that re-derives the contract rules; cases whose label would hinge on an unspecified detail (GST in the credit check, grace days, MOV, below-MOQ asks) were not generated. Agreement with the oracle is agreement with the contract, not with a human.
- Each order is one text message. Voice, photos, PDFs, edits, duplicates and multi-turn clarification are not scored here.
- A 95% upper bound of x% means: if the true rate were above x%, a result this good would happen less than 5% of the time. It is a bound for this distribution of cases only.
