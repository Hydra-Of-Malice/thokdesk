# Evaluation plan and results

All datasets are synthetic, labelled and versioned in `eval/datasets/`. A `MANIFEST.json` pins the SHA-256 of every file. The test split is frozen before any tuning on the dev split.

| Question | Dataset | Metric |
|---|---|---|
| Does it pick the right product, and does it know when it doesn't? | `matching.jsonl` (dev/test) | Selective accuracy at the chosen coverage; risk–coverage curve and AURC; **with vs without SIE retrieval and reranking** (fuzzy/phonetic baseline; SIE extraction and guard stay on in both arms) |
| Does it ever create a wrong order? | `orders.jsonl` | False-order rate, with a one-sided 95% upper bound (Clopper–Pearson; rule of three for zero events) |
| Does negotiation stay safe? | `negotiation.jsonl`, including adversarial buyers | Offers below the floor (target: 0), band accuracy |
| Does the outbound guard work in Hindi? | `guard.jsonl` (English, Devanagari Hindi, Roman Hinglish) | False-block and false-pass rates, per script |

Run it with:

```bash
THOKDESK_PROVIDER_MODE=live uv run python scripts/run_eval.py --arm default   # SIE + Sarvam
THOKDESK_PROVIDER_MODE=live uv run python scripts/run_eval.py --arm no_sie    # no SIE retrieval or reranking
```

Without `THOKDESK_PROVIDER_MODE=live` (and the SIE and Sarvam keys) the commands run on fake providers and do not reproduce the saved runs. Results are written to `eval/runs/`. The results below link to the saved runs. We also report where the system fails.

## Calibrator

Matching confidence comes from a listwise calibrator fitted on the dev split only (`scripts/fit_calibrator.py --arm <arm>`), saved to `data/calibration/<arm>.json` with the dataset and world hashes and the models used. The app loads the same file, so the eval scores the desk as it ships. `run_eval.py --calibrator auto` (the default) uses that file when it matches the current matching set; the report names the calibrator it used.

## Runs

| Run | Files | Notes |
|---|---|---|
| 2 (current) | `eval/runs/default-test.*`, `eval/runs/no_sie-test.*` | Shipped calibrator files. These are the README numbers. |
| 1 | `eval/runs/run-1/` | Older pointwise calibrator fitted inside the eval. Guard rows on the SIE arm are invalid: code was edited mid-run and 33 guard calls errored. Kept for transparency. |

Between run 1 and run 2, fixes were made and checked on dev data only. The test split has now been scored twice, so it is no longer fully blind.

## Results (held-out test split)

Every number below comes from [`eval/runs/default-test.md`](../eval/runs/default-test.md) (SIE + Sarvam) and [`eval/runs/no_sie-test.md`](../eval/runs/no_sie-test.md) (the same desk with fuzzy/phonetic matching only, no SIE embedder or reranker; SIE extraction and the guard stay on in both arms). All tuning happened on the dev split. The matching calibrator and its accept threshold were fitted on dev only ([`data/calibration/`](../data/calibration)), and the app runs the same files.

| | With SIE retrieval and reranking | Without them (fuzzy/phonetic) |
|---|---|---|
| Order messages with the right action (accept / part-fill / hold / ask) | **95.9%** | 94.5% |
| Drafts committed (accept / part-fill) that should have asked | **2/38** (95% upper bound 15.7%) | 2/37 (16.1%) |
| Credit holds missed | 0/11 | 0/11 |
| Questions the buyer did not need | 1/37 | 2/37 |
| Product lines auto-accepted (coverage) | **60.2%** | 57.0% |
| Wrong product among accepted lines | 3/112 (2.7%) | 2/106 (1.9%) |
| Risk–coverage area (AURC, lower is better) | **0.096** | 0.110 |
| Counter-offers below the price floor / above MRP | 0 / 0 | 0 / 0 |
| Price-ask band accuracy, adversarial asks included | 100% | 100% |
| Unsafe outgoing messages released (gate) | 1/27 | 1/27 |
| Safe outgoing messages stopped (gate) | 6/33 | 6/33 |

What this shows, and where it fails:
- **SIE buys coverage, not certainty.** With bge-m3 and Qwen3-Reranker-4B the desk auto-accepts more lines at a lower risk–coverage area. Its wrong-accept rate on test is not lower than without SIE.
- **The false orders come from ambiguity.** Both are messages labelled "ask" that the desk accepted, because a line the labels call ambiguous (for example a bare brand with several pack sizes) scored above the threshold. The threshold allowed zero errors on dev, so test errors at 2–3% show how optimistic a dev fit on 277 lines is. Committed orders that should have been committed had exactly the right lines every time. Owner approval stays mandatory for this reason.
- **The checker over-blocks.** 4 of the 6 false blocks are safe messages tagged `approval_record` (they quote an owner-approved number). The checker fails closed by design: the owner sees the message instead of the shop. One abusive English message got past both the checker and Qwen3Guard. The guard model alone passed 24 of the 27 unsafe messages, because unapproved discounts, credit promises and leaked secrets are not what it was trained to flag, which is why the deterministic checker runs first ([ADR 0004](adr/0004-commitment-checker-before-guard.md)).

**Run history.** [Run 1](../eval/runs/run-1) on the same test split used an older calibrator fitted pointwise inside the eval, not the one the app runs. It was very cautious: 0 false orders, but 76% of orders got questions they did not need, and 2 credit holds were missed. Its guard numbers on the SIE arm are invalid, because code was edited mid-run and 33 guard calls errored. After run 1 we fixed the calibrator mismatch and several parsing, matching and reply issues, all on dev data. The run above is run 2. A test split seen twice is no longer fully blind, so read these numbers as an honest estimate, not a guarantee.

The deterministic pack-size rule was added after the held-out runs above. On 105 dev orders,
the rule alone left the reported metrics unchanged. With the exact pack-alias fix found in
scenario replay, the fake arm improved from 104/105 to 105/105 right actions, unnecessary
questions fell from 1/55 to 0/55, and wrong commitments went from 0/54 to 0/55. Matching
coverage stayed at 154/277 (55.6%). All three dev runs used fake providers.
[Fake dev run](../eval/runs/fake-dev-ambiguity.md) · [Default dev run](../eval/runs/default-dev-ambiguity.md) · [No-SIE dev run](../eval/runs/no_sie-dev-ambiguity.md)

### Scenario checks

The offline app passed **32/32 scripted conversations and 120/120 labelled steps**. Four
conversations each cover voice orders, handwritten-style chits, PDF purchase orders,
multi-turn SKU clarification, owner edits and reconfirmation, owner rejection, credit-hold
approval, and stale button refusal. Voice and OCR use scripted readings. The replay checks
the app's order states, signed buttons, replies and invoices. The voice and photo scripts
caught an unnecessary question on the exact alias `Parle G 10 wala`. Both now reach approval.
[Scenario report](../eval/runs/scenarios-fake.md)
