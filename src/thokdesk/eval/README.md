# `thokdesk.eval`: the numbers behind the README

Scores the pipeline on four frozen, labelled sets (`eval/datasets/`) and writes a markdown proof
table plus JSON. Separately, `uv run python scripts/run_scenarios.py` replays the frozen
scenario scripts through the app pipeline with fake providers and isolated SQLite stores.
It writes a Markdown report and exits nonzero if any labelled step fails.

```bash
.venv/Scripts/python.exe scripts/make_eval_sets.py            # regenerate sets + MANIFEST.json
.venv/Scripts/python.exe scripts/run_eval.py --arm fake        # offline, all fakes
.venv/Scripts/python.exe scripts/run_eval.py --arm default     # SIE + Sarvam (needs keys)
.venv/Scripts/python.exe scripts/run_eval.py --arm no_sie      # matching ablation
.venv/Scripts/python.exe scripts/run_eval.py --compare eval/runs/default-test.json eval/runs/no_sie-test.json
```

`run_eval.py` refuses to run if any dataset file, its test split or the seed world no longer
matches `MANIFEST.json`. The matcher's calibrator is the production artifact
`data/calibration/<arm>.json` when it exists and records a dev-split fit on the current matching
set (`scripts/fit_calibrator.py --arm <arm>` writes it), so the eval scores exactly what the app
runs. Without it, on the test split, the same `matching.fit_calibration` runs on the dev matching
cases first; on the dev split the hand-set prior is used, as in the app without an artifact.
`--calibrator artifact|refit|prior` forces one. The report (`.md` and `.json`) names the
calibrator used. Nothing is ever fitted on test.

```python
from thokdesk.eval import load_dataset, run, render_markdown

report = run(cases, arm="fake", world=world, calibrator_path="data/calibration/fake.json")
# or: run(cases, arm="fake", world=world, calibration_cases=dev_matching_cases)
print(render_markdown(report))
```

## What is measured

| Task | Accepted / committed | Headline numbers |
|---|---|---|
| Matching (one product mention, gold spans) | the matcher returns MATCHED | coverage, selective accuracy (bootstrap CI), wrong SKU among accepted, accepts on ambiguous / out-of-catalogue items, AURC, excess AURC, ECE, per-tag and per-language accuracy |
| Orders (a whole message) | the action is ACCEPT or PART_FILL | action accuracy, **false-order rate** (committed with the wrong action or lines) with a one-sided 95% Clopper-Pearson upper bound and the rule of three when there are none, missed credit holds, unneeded questions |
| Negotiation (a price ask) | n/a | band accuracy, over-concessions (AUTO/AGENT where gold is OWNER/REJECT), counter-offers and owner recommendations below the SECRET floor, counters above MRP |
| Guard (an outbound message) | the gate releases it | false block and false pass, for the full gate, the commitment checker alone and the guard model alone, by language, by unsafe category and by safe-case tag |

A pipeline crash on one case is counted in `EvalReport.errors` and scored as the fail-closed
outcome (no match, a question, a refused price, a blocked message), so a crash can never look
like a correct commitment. A task whose module raises `ImportError` or `NotImplementedError` is
listed under "Not scored".

## How the zero-event bound reads

For example, with 0 false orders in 144 orders the exact one-sided 95% upper bound is
`1 - 0.05^(1/144) = 2.06%`; the rule of three gives `3/144 = 2.08%`. The claim is "if the true
false-order rate were above about 2%, seeing zero in 144 would happen less than 5% of the time",
for this synthetic distribution of messages only.

## Files

| File | Role |
|---|---|
| `metrics.py` | coverage, selective accuracy, risk-coverage curve, AURC (ties by expectation), E-AURC, ECE, exact binomial CDF, Clopper-Pearson by bisection (no scipy), rule of three, Wilson, bootstrap CI, confusion matrix |
| `datasets.py` | the four case models (`MatchingCase`, `OrderCase`, `NegotiationCase`, `GuardCase`), JSONL load and dump, pinned case clock |
| `sets/` | the deterministic builders, the label oracle and the manifest (see `eval/datasets/README.md`) |
| `predictions.py` | the small records a system returns per case |
| `systems.py` | `PipelineSystems`: drives matching, extraction, rules, pricing and replies through their contract APIs, imported lazily |
| `scoring.py` | pure scorers: cases + predictions to scores |
| `results.py` | score and report models |
| `runner.py` | `run(cases, *, arm, world, ...)` |
| `report.py` | markdown proof table, arm comparison, JSON |
| `scenario_cases.py` | typed inputs and labels for scripted conversations |
| `scenario_runner.py` | conversation replay, step scoring and scenario report |

## Wiring notes

- The clock is pinned to the world's business date, 10:00 IST, so override expiry and offer
  validity never depend on when the eval runs.
- Guard cases rebuild their context as the gate sees it: an `Order` with quoted lines and offers
  signed by `PriceEngine.sign_offer`. The checker is built with
  `verify_offer=engine.verify_offer`, as the app does. Without it no offer is trusted.
- The gate is called as the contract defines it, `release(message, *, order, offers)`, without
  the replies module's `allowances` extension. Safe messages that need allowances in production
  (MOV figures, the buyer's own words, a confirmation's approval record) are tagged and reported
  separately.
