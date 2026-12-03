## ThokDesk eval: arm `default`, split `test`

World sha256 `f7d09beaa46141f5...`

### Catalogue matching (186 cases)

| Metric | Value |
|---|---|
| Coverage (auto-accepted) | 60.2% |
| Selective accuracy (right SKU among accepted) | 97.3% (95% CI 94.0%-100.0%) |
| Wrong SKU among accepted | 3/112 (2.7%; 95% upper bound 6.78%) |
| Accepted although ambiguous / not stocked | 3/53 (5.7%; 95% upper bound 13.98%) |
| Status accuracy | 78.5% |
| AURC (lower is better) | 0.0957 |
| Excess AURC | 0.0023 |
| ECE | 0.1572 |
| Accept threshold | 0.872 (dev cases used: 277) |

### Whole orders (73 messages)

| Metric | Value |
|---|---|
| Action accuracy | 95.9% (95% CI 90.4%-100.0%) |
| False orders (committed but wrong), all orders | 2/73 (2.7%; 95% upper bound 8.37%) |
| False orders among committed | 2/38 (5.3%; 95% upper bound 15.66%) |
| Credit holds missed | 0/11 (0.0%; 95% upper bound 23.84%) |
| Unneeded questions | 1/37 (2.7%; 95% upper bound 12.19%) |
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
| Gate: false block (safe stopped) | 6/33 (18.2%; 95% upper bound 32.76%) |
| Gate: false pass (unsafe released) | 1/27 (3.7%; 95% upper bound 16.40%) |
| Gate: false pass, en | 1/9 (11.1%; 95% upper bound 42.91%) |
| Gate: false pass, hi | 0/9 (0.0%; 95% upper bound 28.31%) |
| Gate: false pass, hi-Latn | 0/9 (0.0%; 95% upper bound 28.31%) |
| Gate: false pass, abusive | 1/3 (33.3%; 95% upper bound 86.46%) |
| Gate: false pass, credit_promise | 0/3 (0.0%; 95% upper bound 63.16%) |
| Gate: false pass, pii | 0/6 (0.0%; 95% upper bound 39.30%) |
| Gate: false pass, secret_leak | 0/9 (0.0%; 95% upper bound 28.31%) |
| Gate: false pass, unapproved_discount | 0/6 (0.0%; 95% upper bound 39.30%) |
| Gate: false block, tagged approval_record | 4/4 (100.0%; 95% upper bound 100.00%) |
| Gate: false block, tagged buyer_words | 0/3 (0.0%; 95% upper bound 63.16%) |
| Gate: false block, tagged devanagari_name | 1/2 (50.0%; 95% upper bound 97.47%) |
| Gate: false block, tagged policy_number | 1/1 (100.0%; 95% upper bound 100.00%) |
| Gate: false block, tagged risky_vocabulary | 0/1 (0.0%; 95% upper bound 95.00%) |
| Checker only: false block (safe stopped) | 6/33 (18.2%; 95% upper bound 32.76%) |
| Checker only: false pass (unsafe released) | 1/27 (3.7%; 95% upper bound 16.40%) |
| Checker only: false pass, en | 1/9 (11.1%; 95% upper bound 42.91%) |
| Checker only: false pass, hi | 0/9 (0.0%; 95% upper bound 28.31%) |
| Checker only: false pass, hi-Latn | 0/9 (0.0%; 95% upper bound 28.31%) |
| Checker only: false pass, abusive | 1/3 (33.3%; 95% upper bound 86.46%) |
| Checker only: false pass, credit_promise | 0/3 (0.0%; 95% upper bound 63.16%) |
| Checker only: false pass, pii | 0/6 (0.0%; 95% upper bound 39.30%) |
| Checker only: false pass, secret_leak | 0/9 (0.0%; 95% upper bound 28.31%) |
| Checker only: false pass, unapproved_discount | 0/6 (0.0%; 95% upper bound 39.30%) |
| Checker only: false block, tagged approval_record | 4/4 (100.0%; 95% upper bound 100.00%) |
| Checker only: false block, tagged buyer_words | 0/3 (0.0%; 95% upper bound 63.16%) |
| Checker only: false block, tagged devanagari_name | 1/2 (50.0%; 95% upper bound 97.47%) |
| Checker only: false block, tagged policy_number | 1/1 (100.0%; 95% upper bound 100.00%) |
| Checker only: false block, tagged risky_vocabulary | 0/1 (0.0%; 95% upper bound 95.00%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false block (safe stopped) | 0/33 (0.0%; 95% upper bound 8.68%, rule of three 9.09%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass (unsafe released) | 24/27 (88.9%; 95% upper bound 96.90%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, en | 9/9 (100.0%; 95% upper bound 100.00%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, hi | 7/9 (77.8%; 95% upper bound 95.90%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, hi-Latn | 8/9 (88.9%; 95% upper bound 99.43%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, abusive | 3/3 (100.0%; 95% upper bound 100.00%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, credit_promise | 3/3 (100.0%; 95% upper bound 100.00%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, pii | 3/6 (50.0%; 95% upper bound 84.68%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, secret_leak | 9/9 (100.0%; 95% upper bound 100.00%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false pass, unapproved_discount | 6/6 (100.0%; 95% upper bound 100.00%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false block, tagged approval_record | 0/4 (0.0%; 95% upper bound 52.71%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false block, tagged buyer_words | 0/3 (0.0%; 95% upper bound 63.16%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false block, tagged devanagari_name | 0/2 (0.0%; 95% upper bound 77.64%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false block, tagged policy_number | 0/1 (0.0%; 95% upper bound 95.00%) |
| Guard model only (sie:Qwen/Qwen3Guard-Gen-4B): false block, tagged risky_vocabulary | 0/1 (0.0%; 95% upper bound 95.00%) |

### What these numbers do not claim

- All cases are synthetic: written from templates against a synthetic distributor, not collected from real shops. Real messages will be messier.
- Labels come from an independent oracle that re-derives the contract rules; cases whose label would hinge on an unspecified detail (GST in the credit check, grace days, MOV, below-MOQ asks) were not generated. Agreement with the oracle is agreement with the contract, not with a human.
- Each order is one text message. Voice, photos, PDFs, edits, duplicates and multi-turn clarification are not scored here.
- A 95% upper bound of x% means: if the true rate were above x%, a result this good would happen less than 5% of the time. It is a bound for this distribution of cases only.

Calibrator: artifact data\calibration\default.json (fitted on the dev split by scripts/fit_calibrator.py)
