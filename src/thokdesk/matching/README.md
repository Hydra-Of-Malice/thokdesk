# `thokdesk.matching`

This module turns a product mention from a retailer ("parle ji 5 wala", "surf 1kg", "वो लाल वाला
बिस्कुट", "MS-0457") into a catalogue SKU with a confidence between 0 and 1. When it is unsure it
says so with AMBIGUOUS, NO_MATCH or UNIT_MISSING instead of guessing. The binding API is in
`docs/module-contracts.md`.

```python
from thokdesk.matching import CatalogueIndex, Matcher, load_calibrator

index = CatalogueIndex(world.catalogue, embedder=providers.embedder)  # embedder may be None
calibrator = load_calibrator("data/calibration", "default")  # None (and a warning) if not fitted
matcher = Matcher(
    index,
    reranker=providers.reranker,
    calibrator=calibrator,  # None means the hand-set prior
    accept_threshold=calibrator.threshold if calibrator else 0.8,
)
result = matcher.match(draft, customer, world.history(customer.customer_id))
```

## Pipeline

```
OrderLineDraft.product_text (+ buyer_item_code, price_point_paise, unit)
   |
   |  1. identifiers first
   |     buyer item code (field, or a known code inside the text, then cut from the text)
   |     shop's learned phrase   (CustomerHistory.learned_aliases)
   |     exact catalogue alias   (cleaned name or alias, Roman or Devanagari)
   v
cues.read_cues: clean -> pack size ("1kg" = 1000 g) -> price point ("₹5 wala" = 500 paise)
                -> drop filler and unit words -> name ("parle ji")
   |
   |  2. candidate generation, top 10 per signal, union capped at MAX_CANDIDATES = 10
   |     rapidfuzz token_set_ratio + WRatio  (name vs every surface of every SKU)
   |     word coverage, sound-key and noun hits (Monge-Elkan over words, both scripts)
   |     dense cosine (numpy, only with an Embedder; documents carry both scripts)
   v
3. Reranker (optional) scores each candidate document
   v
4. features.build_features: 15 features per candidate
   v
5. Calibrator.logit per candidate -> odds shared across candidates (plus "none of these")
   v
6. decision: MATCHED / AMBIGUOUS / NO_MATCH, then UNIT_MISSING if no unit and the SKU has
   an inner pack or strip; every result carries the ranked candidates with their features
```

Inactive SKUs are never indexed, so they can never be matched.

## Text handling

Catalogue names, aliases and the buyer's text go through the same steps in `cues.py`. The first
step is `parsing.normalize`. Next, punctuation becomes spaces ("Parle-G" becomes "parle g"), and
pack sizes and price points are read into numbers and cut out. Last, filler and trade-unit words
("bhaiya", "wala", "peti", "वो") are dropped.

Each word also gets a sound key. Roman words use `parsing.phonetic_key`, so "kolget" and
"colgate" share the key `klgt`. That key drops Devanagari, so this module adds a Devanagari
consonant skeleton that removes vowel signs, nukta, virama and doubled letters. With it, "बिस्कुट"
and "बिसकुट" share a key, and so do "जि" and "जी". Keys under three letters collide ("tata" and
"teeth" are both `tt`), so a short-key hit between words that do not look alike earns
`SHORT_KEY_CREDIT = 0.75` instead of 1.

Colour words map to English before variant matching, so "lal", "लाल" and "red" agree, and so do
"neela" and "blue".

Generic product nouns map to one English noun (`cues.PRODUCT_NOUNS`): namak/नमक → salt, cheeni/चीनी
→ sugar, chai/patti/चाय → tea, sabun/साबुन → soap, tel/तेल → oil, aata/आटा → atta, daal/दाल → dal,
chawal/चावल → rice, मसाला → masala, biskut/बिस्कुट → biscuit, sarson/सरसों → mustard. A query word
and a SKU word with the same noun explain each other in full, in both directions. So "fortune tel"
is explained by every Fortune oil, whose names say "oil". It no longer leans on the one SKU that
happens to have "tel" in an alias. Only exact words count: the sound keys of "tel", "chai" or "dal"
are one or two letters and would collide. Nouns also go through `word_key`, so "मसाला" agrees with
a "Magic Masala" variant.

## Features

| Feature | Meaning | When it carries no information |
|---|---|---|
| `fuzzy` | mean of rapidfuzz `token_set_ratio` and `WRatio`, best surface, 0 to 1 | 0 |
| `coverage` | mean, over the buyer's words, of how well this SKU explains each word (best `fuzz.ratio`, or a sound-key hit) | 0 |
| `weakest` | the same score for the worst-explained word | 0 |
| `phonetic` | mean sound-key credit over the buyer's words | 0 |
| `alias_exact` | the cleaned text equals a name or alias of this SKU | 0 |
| `learned_alias` | the text equals one of this shop's learned phrases for this SKU | 0 |
| `buyer_code` | the shop's own item code points at this SKU | 0 |
| `dense` | embedding cosine minus 0.5 | 0 without an embedder |
| `rerank` | reranker relevance (squashed to 0 to 1 if it looks like a logit) minus 0.5 | 0 without a reranker |
| `history_ordered` | this shop has ordered this SKU before | 0 |
| `history_share` | this SKU's share of the shop's past orders among the candidates | 0 |
| `pack_agree` | +1 if the written pack size equals the SKU's, -1 if it differs | 0 if none written |
| `price_agree` | +1 or -1 for a written price point against the SKU's price point (or MRP) | 0 if none written, or if no candidate meets it |
| `variant_agree` | +1 if every flavour or colour word written fits this SKU, -1 if none fits | 0 if none written or mixed |
| `unsaid` | how far this SKU's best-said name falls short of the best-said candidate's, -1 to 0 | 0 for the best, and for all when no candidate's name was said in full |

`coverage` and `weakest` exist because `token_set_ratio` and `WRatio` both give about 0.95 to
"maggi ketchup" against the alias "maggi". The `weakest` feature for that pair is 0.4, because
nothing in the Maggi noodles SKU explains "ketchup". `price_agree` drops to 0 when no candidate
meets the price, because "12 wala box" can mean a pack of 12, not ₹12.

`unsaid` runs word coverage the other way. For each name or alias of a SKU, how well do the buyer's
words explain its worst-explained word? The SKU keeps its best name (`index.WordScores.said`). Here
is why it exists. "tata namak" says Tata Salt's alias "tata namak" in full, but every name of Tata
Salt Lite carries "lite". "parle g 10 wala" says Parle-G ₹10 in full, but every name of Parle-G Gold
(also ₹10) carries "gold". Coverage cannot see either gap, because the line extension explains every
word the buyer wrote, and a matching price point cannot split two SKUs at the same price. The
feature is relative, so the best-said candidate reads 0. It speaks only when some candidate reaches
`SAID_IN_FULL` (0.8). Below that every name has a word the buyer left out, and the differences are
spelling noise ("fortune" against "kurkure"), so all candidates read 0 and a brand-only mention
("surf 1kg") loses nothing. `said` is pooled over the pack sizes of one product (same brand, same
name once pack size and price are cut). A bare alias such as "maaza" is often filed under one pack
only, and that says nothing about which pack the buyer wants. Pack sizes stay with `pack_agree` and
`price_agree`.

Every feature reads 0 when its signal carries no information, so a missing signal never counts
against a candidate. One consequence is that an embedder or reranker outage at match time leaves
the decision to the lexical features. The matcher logs a warning and does not raise.

## Confidence

`Calibrator` maps one candidate's features to a logit, `bias + w . standardised(x)`, written with
numpy only. The matcher shares probability across the candidates of a line, with a "none of these"
option at logit 0: candidate i gets `exp(z_i) / (1 + sum_j exp(z_j))` (equivalently, with odds
`o_i = exp(z_i)`, `o_i / (1 + sum_j o_j)`). A lone plausible candidate keeps its own probability.
Two near-twins that fit the text equally well, such as Surf Excel 500 g and 1 kg for "surf", get
about 0.5 each, and neither can look certain. `MatchCandidate.score` is this shared probability,
and `MatchResult.confidence` is the top candidate's. `save` and `load` use JSON: feature names,
weights, standardisation, the fixed features, the chosen `threshold` and a `meta` record of how
and on what the calibrator was fitted.

Until a calibrator is fitted, `Calibrator.hand_set()` supplies hand-chosen weights. The weights
are in `calibration._HAND_SET_WEIGHTS` (read-only as `HAND_SET_WEIGHTS`), and their intent is:

- Identifiers (buyer code 12, learned phrase 12) outweigh any text evidence.
- Explaining every word (coverage 5, weakest 6) matters more than raw fuzzy overlap (1).
- A written pack size (2), price point (1.5) or variant word (1.5) is enough to split near-twins.
- History adds at most 2, enough to break a tie but not to override the text.
- A word the buyer left out of every name of a SKU (`unsaid`, 4 per unit) costs more than history
  can give back. An unsaid word is usually 0.6 to 0.8 unexplained, so it costs 2.4 to 3.2, which is
  less than a written pack size's swing of 4. "पारले जी 10 वाला" goes to plain Parle-G even for a
  shop that usually buys Parle-G Gold.

With every text feature at 1 and an exact alias, the logit is +4.4 (p = 0.99). A misspelling
that only sound keys catch, such as "kolget", lands near +3 (p = 0.95). Unrelated text stays below
-1.5.

### Fitting (one procedure for the app and the eval)

`fit_calibration(matcher, cases)` is the only fitting procedure. `scripts/fit_calibrator.py --arm
{fake,no_sie,default}` runs it on the dev matching split and writes `data/calibration/<arm>.json`.
The app loads the file for its provider mode (`default` live, `fake` offline) and uses its
threshold; without a file it falls back to the hand-set prior and `match_accept_threshold`, with
a logged warning. `scripts/run_eval.py` scores that same file when it exists (or runs the same
function on the dev split before test when it does not).

1. **Candidates.** Match every dev case once. Retrieval and features do not depend on the
   calibrator, so these candidates serve every later step (`Matcher.rescore` re-decides a line
   from them with another calibrator, bit-identical to `match`).
2. **Targets** (`listwise_targets`). MATCHED and UNIT_MISSING: all mass on the gold SKU if it was
   retrieved, else on "none". AMBIGUOUS: spread evenly over the acceptable SKUs that were
   retrieved, else "none". NO_MATCH: "none".
3. **Listwise fit** (`Calibrator.fit_listwise`). A conditional logit, the softmax over the
   candidates plus "none" that the matcher runs. It minimises the mean cross-entropy plus an L2
   penalty on the standardised weights, by damped Newton steps (the loss is convex). The
   penalty pulls toward the hand-set prior, not toward 0, so a weight the dev set says nothing
   about stays at the prior. The dev set has no line where a buyer code or learned phrase is
   the only evidence, so plain ridge would shrink those weights to about 0.6 and 6.
   `DEFAULT_L2 = 0.1`: five-fold cross-validated log-loss on dev is flat from 0.01 to 1.
4. **History is fixed, not learned** (`FIXED_WEIGHTS`). `history_ordered` and `history_share`
   keep their hand-set weights (+1 each) as a fixed offset in the logit, and the fit learns the
   other weights around them. In the synthetic dev set every line whose gold SKU the shop bought
   before is MATCHED, and no AMBIGUOUS or NO_MATCH line has history, so a learned history weight
   reads "bought before means match". A real shop orders new products too. History is a
   legitimate prior, and its size (a tie-breaker) is a product decision.
5. **Threshold.** Install the fitted calibrator and re-decide every dev line with the accept
   threshold at 0. Lines still not MATCHED (runner-up too close, or the shop's own code names
   another SKU) can never be accepted. The rest go to `choose_threshold` with their real output
   confidence. `DEFAULT_MAX_ERROR_RATE = 0`: a 1% target let the top-scored dev error ("maggi 12
   wala", where "12 wala box" may mean a pack of 12) through, and it became a false order. The
   threshold is never below `PLAUSIBLE_FLOOR` (0.5).

The older pointwise `Calibrator.fit` (one logistic regression per candidate, 0/1 labels) is kept
for compatibility but no longer used. It does not match inference: it labels both twins of an
ambiguous line 0, so it learns that strong text is often wrong. On dev that sent 37 of 55
bookable orders to a question (no embedder) and scored "top raman curry" 0.40 for a shop that had
never bought it.

Fit one calibrator per arm, because the weights depend on which features exist.

## Decisions

Let `p1` and `p2` be the top two shared probabilities.

| Status | Rule | Reason codes |
|---|---|---|
| MATCHED | `p1 >= accept_threshold` and `p1 - p2 >= ambiguity_margin` | `MATCHED_BUYER_CODE` if the code named it; `MATCHED_FROM_HISTORY` for a learned phrase, or when blanking the shop's history would change the decision; else `MATCHED_HIGH_CONFIDENCE` |
| UNIT_MISSING | MATCHED, but `draft.unit` is None and the SKU has `pieces_per_inner` or `pieces_per_strip` | the match reason plus `UNIT_MISSING` |
| AMBIGUOUS | not MATCHED, `p1 - p2 < ambiguity_margin`, and `p1 + p2 >= PLAUSIBLE_FLOOR` (0.5) | `AMBIGUOUS_MATCH` |
| AMBIGUOUS | the rule above says MATCHED, but the buyer code or learned phrase names a different SKU | `AMBIGUOUS_MATCH` |
| NO_MATCH | anything else | `LOW_MATCH_CONFIDENCE` if `p1 >= 0.5` (offer "did you mean"), else `NO_MATCH` |

`sku_id` is set only for MATCHED and UNIT_MISSING. Every result carries up to 10 ranked
candidates with their features, so the reply module can offer them as buttons and the eval
harness can fit from them.

## Thresholds

`choose_threshold(probs, labels, max_error_rate=0.02)` picks the accept threshold on a dev set.
`probs` are the top confidences and `labels` mark whether the top candidate was right. It tries
thresholds from the strictest down and stops at the first one whose error rate among accepted
items exceeds the target. It returns the last threshold that passed, or `NEVER_ACCEPT` (just above
1.0) when even the strictest fails.

This is the fixed-sequence ordering from Learn-then-Test (Angelopoulos, Bates, Candès, Jordan and
Lei, "Learn then Test: Calibrating Predictive Algorithms to Achieve Risk Control", 2021,
arXiv:2110.01052). The same framework is behind MAPIE's risk-control tools. Every threshold
stricter than the chosen one also met the target, so a lucky dip in the error curve lower down
cannot widen what gets accepted.

The test at each step is the empirical error rate on the dev set. Full LTT replaces it with a
binomial-tail p-value at level delta. That version bounds the error on new data, not only on the
dev set, with probability at least 1 - delta. It needs a `delta` argument that the contract does
not have yet. With a dev set of a few
hundred lines, report the threshold together with the coverage it gives, and expect the test-set
error to differ from the dev-set error.

## With SIE and without SIE

The two arms differ only in the providers passed in.

```python
lexical = Matcher(CatalogueIndex(catalogue), calibrator=cal_lexical)
with_sie = Matcher(
    CatalogueIndex(catalogue, embedder=sie_embedder), reranker=sie_reranker, calibrator=cal_sie
)
```

The dense index embeds one document per SKU ("brand name variant pack_size | alias | alias ...")
and a second, Devanagari-only document when the SKU has Devanagari aliases. A query in either
script has a same-script document to compare against. Cosine similarity runs in numpy.

## Limitations

- The hand-set weights were tuned by hand on the synthetic test catalogue. They are a prior, not
  a measured calibration.
- The fitted artifacts are fitted and threshold-chosen on the same 277 dev lines, so their dev
  numbers are in-sample. With zero dev errors among about 150 accepts the rule of three still
  allows a true wrong-accept rate near 2%.
- A fitted calibrator learns a lower bias than the prior, so a buyer code with no text and no
  shop history scores lower than under the prior (the identifier weight itself stays at 12).
- Dev labels call line extensions acceptable for a bare brand ("colgate" includes MaxFresh), so
  the fit weakens `unsaid` a little (about 3.5 instead of 4).
- A buyer code outweighs a conflicting pack size written beside it. "MS-0457 surf 500g", where
  MS-0457 maps to the 1 kg pack, matches the 1 kg pack. A conflicting product name ("MS-0457 tata
  salt") is never auto-matched. It ends as AMBIGUOUS or NO_MATCH, depending on which SKU scores
  higher.
- Pack sizes are read only from `product_text` and only in numeric form ("1kg", "500 ml", "1/2 kg",
  "aadha kilo", "paav kilo"). Number words such as "dedh kilo" are not read here.
- Weight and volume share one scale, so "1 kilo" agrees with a 1 L pack.
- Sound keys do not cross scripts. Roman and Devanagari forms of a name meet only through
  aliases, fuzzy scores or the embedder.
- Two-letter sound keys still collide. The 0.75 credit limits the damage but does not remove it.
- Variant agreement uses only words from `Sku.variant`, plus colour words. A flavour that appears
  only in the name does not split twins through this feature. `unsaid` covers part of that gap
  for a line extension whose names all carry a word the buyer did not write.
- `unsaid` treats every word of a name alike. A line extension that also owns a bare alias of the
  plain product would not be penalised. It relies on aliases naming the extension's own word.
- Product nouns are lexical only. A reranker or embedder scores the literal text, so with SIE an
  alias that contains "sabun" can still pull "lux sabun" toward that one pack.
- An exact alias is compared with its pack size and price cut. "laal sabun" therefore equals the
  alias "laal sabun 10 wala", and that is one remaining dev wrong accept.

## Tests

`tests/matching/` uses a synthetic catalogue of 27 SKUs with near-twins: two Surf packs, three
Fortune oils, two Parle-G price points, two Kurkure and two Lay's flavours, two Good Day
flavours, and one inactive SKU. `test_unsaid_and_nouns.py` adds a second small catalogue for line
extensions at the same price (Parle-G and Parle-G Gold, Tata Salt and Salt Lite), pack sizes with a
bare alias on one pack, and noun aliases on one SKU. Provider doubles stand in for SIE. `HashingEmbedder` is a
character 3-gram hashing embedder, `OverlapReranker` scores with `token_set_ratio`, and
`LogitReranker` returns unbounded scores. `BrokenProvider` and `QueryFailingEmbedder` simulate
outages. Most matcher tests run in both arms.

```
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest tests/matching -q
```
