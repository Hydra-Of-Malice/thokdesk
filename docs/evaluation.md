# Evaluation plan: how the README's "Proof" numbers are produced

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

Without `THOKDESK_PROVIDER_MODE=live` (and the SIE and Sarvam keys) the commands run on fake providers and do not reproduce the saved runs. Results are written to `eval/runs/`. Every number in the README links to a run file. We also report where the system fails.

## Calibrator

Matching confidence comes from a listwise calibrator fitted on the dev split only (`scripts/fit_calibrator.py --arm <arm>`), saved to `data/calibration/<arm>.json` with the dataset and world hashes and the models used. The app loads the same file, so the eval scores the desk as it ships. `run_eval.py --calibrator auto` (the default) uses that file when it matches the current matching set; the report names the calibrator it used.

## Runs

| Run | Files | Notes |
|---|---|---|
| 2 (current) | `eval/runs/default-test.*`, `eval/runs/no_sie-test.*` | Shipped calibrator files. These are the README numbers. |
| 1 | `eval/runs/run-1/` | Older pointwise calibrator fitted inside the eval. Guard rows on the SIE arm are invalid: code was edited mid-run and 33 guard calls errored. Kept for transparency. |

Between run 1 and run 2, fixes were made and checked on dev data only. The test split has now been scored twice, so it is no longer fully blind.
