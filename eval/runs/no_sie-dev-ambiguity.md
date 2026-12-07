# Pack-size ambiguity on dev, `no_sie` arm

Fake-provider mode substitutes fakes for live providers and disables the embedder and reranker.
All runs used the pinned `no_sie.json` calibrator and scored 105 dev order messages
and 277 dev product mentions. The baseline is commit `806521f`. The pack rule runs
before stock allocation and pricing. The final column also includes the exact catalogue alias
fix found through scenario replay. All runs had zero eval errors.

| Metric | Baseline | Pack rule | Pack rule and exact alias fix |
|---|---:|---:|---:|
| Right action rate | 102/105 (97.1%) | 102/105 (97.1%) | 104/105 (99.0%) |
| Wrong orders among orders scored as committed | 0/53 (0.0%) | 0/53 (0.0%) | 0/55 (0.0%) |
| Unnecessary questions among committable orders | 2/55 (3.6%) | 2/55 (3.6%) | 0/55 (0.0%) |
| Matching coverage (auto-accepted product mentions) | 148/277 (53.4%) | 148/277 (53.4%) | 148/277 (53.4%) |
| Order commitment coverage (accept or part-fill) | 53/105 (50.5%) | 53/105 (50.5%) | 55/105 (52.4%) |

Matching coverage scores the gold-span catalogue matcher upstream of the stock-aware rule.
Commitment coverage gives the share of whole messages scored as ACCEPT or PART_FILL.
The baseline dev runs already had zero wrong commitments. The ambiguity rule left these aggregates
unchanged, and the exact alias fix reduced unnecessary questions. The focused
[rules tests](../../tests/rules/test_pack_ambiguity.py) exercise a high-scoring ambiguous line
and verify that it gets a choice instead of a quote.

Run the same command on each revision to reproduce the comparison.

```sh
THOKDESK_PROVIDER_MODE=fake uv run python scripts/run_eval.py --arm no_sie \
  --split dev --tasks matching,orders --out /tmp/thokdesk-no_sie-dev
```
