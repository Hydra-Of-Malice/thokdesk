# Pack-size ambiguity on dev, `no_sie` arm

Fake-provider mode substitutes fakes for live providers and disables the embedder and reranker. Both runs used the pinned `no_sie.json` calibrator and scored 105 dev order
messages and 277 dev product mentions. Before is commit `806521f`. After adds the
deterministic pack and variant choice before stock allocation and pricing. Both runs had zero eval
errors.

| Metric | Before | After |
|---|---:|---:|
| Right action rate | 102/105 (97.1%) | 102/105 (97.1%) |
| Wrong orders among orders scored as committed | 0/53 (0.0%) | 0/53 (0.0%) |
| Unnecessary questions among committable orders | 2/55 (3.6%) | 2/55 (3.6%) |
| Matching coverage (auto-accepted product mentions) | 148/277 (53.4%) | 148/277 (53.4%) |

Coverage is measured by the gold-span catalogue matcher, upstream of the stock-aware line
rule. The order metrics include that rule. The frozen dev orders already produced zero wrong
commitments at these thresholds, and these summary counts were unchanged. The focused
[rules tests](../../tests/rules/test_pack_ambiguity.py) exercise an ambiguous line with a
high-scoring match and verify that it gets a choice instead of a quote.

Reproduce on each revision with:

```sh
THOKDESK_PROVIDER_MODE=fake uv run python scripts/run_eval.py --arm no_sie \
  --split dev --tasks matching,orders --out /tmp/thokdesk-no_sie-dev
```
