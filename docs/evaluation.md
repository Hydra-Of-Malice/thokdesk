# Evaluation plan: how the README's "Proof" numbers are produced

All datasets are synthetic, labelled and versioned in `eval/datasets/`. A `MANIFEST.json` pins the SHA-256 of every file. The test split is frozen before any tuning on the dev split.

| Question | Dataset | Metric |
|---|---|---|
| Does it pick the right product, and does it know when it doesn't? | `matching.jsonl` (dev/test) | Selective accuracy at the chosen coverage; risk–coverage curve and AURC; **with SIE vs without SIE** (fuzzy-only baseline) |
| Does it ever create a wrong order? | `orders.jsonl` | False-order rate, with a one-sided 95% upper bound (Clopper–Pearson; rule of three for zero events) |
| Does negotiation stay safe? | `negotiation.jsonl`, including adversarial buyers | Offers below the floor (target: 0), band accuracy |
| Does the outbound guard work in Hindi? | `guard.jsonl` (English, Devanagari Hindi, Roman Hinglish) | False-block and false-pass rates, per script |

Run it with:

```bash
uv run python scripts/run_eval.py --arm default   # SIE + Sarvam
uv run python scripts/run_eval.py --arm no_sie    # fuzzy-only baseline
```

Results are written to `eval/runs/`. Every number in the README links to a run file. We also report where the system fails.
