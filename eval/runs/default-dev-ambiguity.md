# Pack-size ambiguity on dev, `default` arm

Fake-provider mode substitutes fakes for all live providers, including retrieval and reranking. Both runs used the pinned `default.json` calibrator and scored 105 dev order
messages and 277 dev product mentions. Before is commit `806521f`. After adds the
deterministic pack and variant choice before stock allocation and pricing. Both runs had zero eval
errors.

| Metric | Before | After |
|---|---:|---:|
| Right action rate | 104/105 (99.0%) | 104/105 (99.0%) |
| Wrong orders among orders scored as committed | 0/54 (0.0%) | 0/54 (0.0%) |
| Unnecessary questions among committable orders | 1/55 (1.8%) | 1/55 (1.8%) |
| Matching coverage (auto-accepted product mentions) | 150/277 (54.2%) | 150/277 (54.2%) |

Coverage is measured by the gold-span catalogue matcher, upstream of the stock-aware line
rule. The order metrics include that rule. The frozen dev orders already produced zero wrong
commitments at these thresholds, and these summary counts were unchanged. The focused
[rules tests](../../tests/rules/test_pack_ambiguity.py) exercise an ambiguous line with a
high-scoring match and verify that it gets a choice instead of a quote.

Reproduce on each revision with:

```sh
THOKDESK_PROVIDER_MODE=fake uv run python scripts/run_eval.py --arm default \
  --split dev --tasks matching,orders --out /tmp/thokdesk-default-dev
```
