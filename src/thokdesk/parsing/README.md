# parsing

Deterministic handling of Hindi, Hinglish and English order text. It does not call a model, the
network or the catalogue. It reads scripts, normalises text, reads numbers and trade units,
splits lines, detects intent and does a baseline extraction. Every number the order desk acts
on comes from here, including the numbers in spans an LLM proposes (see `extraction`).

## Public API

| Function | What it returns |
|---|---|
| `detect_script(text) -> Script` | DEVANAGARI / LATIN / MIXED / UNKNOWN, by letter share |
| `detect_language(text) -> Language` | HINDI if mostly Devanagari, HINGLISH if Roman text has Hindi cue words, else ENGLISH |
| `normalize(text) -> str` | NFC, Devanagari digits to ASCII, Latin lowercased, emoji removed, whitespace collapsed, and every currency form turned into `₹` placed before its number |
| `parse_number_word(token) -> Decimal \| None` | One number written as a word or short phrase: `"pachees"` 25, `"साढ़े तीन"` 3.5, `"paune do sau"` 175 |
| `normalize_unit(token) -> UnitKind \| None` | `"peti"`/`"पेटी"`/`"ctn"` give CASE, `"dabba"` INNER, `"ladi"` STRIP, `"darjan"` DOZEN, `"katta"` BAG, ... |
| `parse_quantities(text) -> list[QuantityMention]` | Every quantity-like number: counts, measures, multipliers, price points and ambiguous `"N wala"` |
| `split_order_lines(text) -> list[str]` | Segments split on newlines, `,` `;` `।` `+` `" / "`, `aur`/`and`/`और`, with numbered and bulleted list markers removed |
| `detect_intent(text) -> Intent` | Keyword rules (see `intent.py` for the order of checks) |
| `rule_extract(text) -> ExtractionResult` | Intent, language and one `OrderLineDraft` per item, `source="rules"` |
| `phonetic_key(text) -> str` | Sound-alike key for Roman Hinglish (`"Parle-G"` == `"parle ji"` == `"prl g"`) |

Also exported, beyond the contract:

* `resolve_quantity(text) -> QuantityMention | None`: the single ordered quantity in a short
  phrase such as `"dhai peti"`. Returns `None` if it is unclear. `extraction` uses it to
  re-read LLM spans.
* `parse_price_paise(text) -> int | None`: one rupee amount in integer paise (`"₹116"`,
  `"116/-"`, `"ek sau solah"` all give 11600).
* `devanagari_key(text) -> str`: the Devanagari twin of `phonetic_key`. It drops vowel signs,
  merges sibilants and collapses doubled consonants, so `"बिस्कुट"` == `"बिसकुट"` and `"पारले"` ==
  `"पार्ले"`. `phonetic_key` ignores Devanagari, which keeps its Roman output stable. Matching
  can switch from its private `_devanagari_key` to this function.

## How it works

```
normalize -> tokenize -> scan (label every number) -> roles (product / unit / filler ...)
          -> items (split a segment, choose each item's quantity) -> rule_extract
```

| File | Job |
|---|---|
| `text.py` | `normalize`, `detect_script`, `phonetic_key`, `devanagari_key` |
| `tokens.py` | Tokenizer (digit runs split from letters, so `"2peti"` is two tokens) and `fold()`, the spelling key used by every lexicon |
| `number_words.py` | Cardinals 0–100 (Roman variants, Devanagari, English), scales, fractions and prefixes |
| `numbers.py` | The number grammar and the context rules for `"do"` and risky words |
| `units.py`, `vocab.py`, `codes.py` | Unit words, cue word lists and buyer item codes (`MS-0457`) |
| `mentions.py` | `scan()`: labels each number with a `MentionKind` |
| `roles.py`, `items.py` | Which words name the product, and which number is the quantity |
| `quantities.py` | `parse_quantities`, `resolve_quantity`, `parse_price_paise` |
| `lines.py`, `intent.py`, `language.py`, `rule_extract.py` | Line splitting, intent, language and the baseline extractor |
| `framing.py` | Drops header and purchase-order address lines that frame a multi-line order |

## Design decisions

* **Ambiguity is kept, never guessed.** A range (`"do-teen peti"`, `"2-3"`, `"do ya teen"`), a
  conflicting echo (`"do (3) peti"`) or two different quantities in one item leave `quantity`
  empty, keep the unit, and add a note such as `"line 1: quantity unclear: 2 or 3"`. The order
  desk then asks the buyer.
* **Every number is labelled.** Each number gets a `MentionKind`:
  * COUNT, MEASURE, MULTIPLIER: quantities;
  * PRICE_POINT: `"₹5 wala"`;
  * WALA: ambiguous, as in `"12 wala box"`;
  * AMBIGUOUS: ranges and conflicts;
  * ASK: `"116 lagao"`, `"116 me do"`, `"₹116 karo"`;
  * REFERENCE: `"130 bahut zyada"`;
  * SPEND: `"₹500 ka kaju"`;
  * also MONEY, PERCENT, TIME (`"15 tareekh"`) and SCHEME (`"12+2"`).

  Only the quantity kinds can become `quantity`.
* **Price points.**
  * `"₹N wala"` and `"10 rupay wala"` are always price points.
  * A bare `"N wala"`/`"N ka"` is a price point only when N is a common retail price (1, 2, 5,
    10, 20 ... 100) and no unit word follows. `"Maggi 12 wala box 3"` keeps `"12 wala"` in the
    product text with no price point, because it may be a box of 12 or the ₹12 pack. The
    matcher and the buyer settle it.
  * `"₹N ka"` above ₹100 is a spend amount: `quantity` stays empty and a note asks for a
    quantity.
* **"saath" is "with" unless a unit follows.** `"Lux saath packet"` is 60 packets. In `"Parle ke
  saath Maggi"`, `"iske saath"` and `"saath me bhejna"`, "saath" is never a number. A possessive
  (`ke`, `iske`, `mere` ...) before it blocks the number reading even when a unit follows.
  "tera", "bara", "tin" and "pav" follow the same rule.
* **"do" is often the verb.** `"bhej do"`, `"kar do"`, `"do na"` and `"mujhe maggi do"` use the
  verb "give". `"do peti"`, `"Lux do"` and `"toor dal do kilo"` use the number 2.
* **Self-corrections win.** In `"do peti... nahi teen kar do"` the last count after
  `nahi`/`sorry`/`matlab` is used, the earlier unit carries over, and a note records it.
* **Pack sizes stay in the name.** `"Surf excel 1 kg wala"`, `"Colgate 100 gram"` and
  `"Clg 200 x 12"` keep the size in `product_text`. A weight is the quantity only when nothing
  else is: `"saade teen kilo jeera khula"` is 3.5 kg. When a line has a count with a unit, a
  bare number is a pack size or variant, not a second item:
  * after a count that opens the line: `"4 peti tata tea premium 250"`;
  * inside the name before the count: `"agarbatti 20 sticks 2 cases"`, `"5 Star x 3 inners"`;
  * `"N pack"` next to a count in another unit: `"maggi 12 pack - 1 peti"`;
  * glued into a name: `"parle 20-20"`, `"Maggi 2-Minute"`.

  A number that ends a second product name is still its quantity (`"parle 2 peti maggi 3"`).
* **Amount between name and count is the pack.** `"parleg 5 rupay 2 carton"` and `"Parle G ₹10
  3 peti"` read the amount as a price point. A currency word after a number belongs to that
  number (`"5 rupay 2 carton"` normalises to `"₹5 2 carton"`).
* **Framing is not an order line.**
  * Greetings, thanks and sign-offs are filler words, so they never become lines:
    `"Dhanyavaad"`, `"धन्यवाद"`, `"Please send the bill too."`, `"deliver by Thursday"`.
  * A first line with no number and a framing word (order, list, maal, following) is a header
    when later lines carry quantities: `"Agarwal ji ka order -"`, `"ye maal bhej dena:"`.
  * In a purchase order with item codes, lines with no code and no number are dropped (store
    name, address).
  * A real product line without a quantity in the middle or at the end is kept, so the desk
    asks.
  * In English, `" and "` with a single word on one side joins a name: `"head and shoulders"`.
* **Segments help each other.**
  * A trailing `", 5 wala"` attaches to the previous line.
  * A lone quantity (`"naya shampoo, 1 darjan"`) completes the previous line.
  * An exclusion (`"Bikaner wala nahi"`) is kept as a note.
  * A lone asked price (`"₹116 karo"`) attaches to the previous line.
* **Purchase orders.** Item codes are found in the original text and their digits are never
  read as quantities. `"x 24"`/`"qty: 24"` are multipliers. In multi-line documents, header rows,
  totals, table rules and `key: value` metadata lines are skipped.
* **Repeat orders.** `"wahi pichhli baar wala bhej do"`/`"same as last time"` give ORDER with no
  lines and the note `"repeat_last_order"`. The orders module fetches the last order.
* **`normalize` puts `₹` before the number** (`"116 rs"`, `"Rs. 116"` and `"116/-"` all become
  `"₹116"`). Matching and replies rely on this.
* **`phonetic_key` changes.** Punctuation now separates words (`"Parle-G"` keys like
  `"parle g"`). `"ch"` is its own sound (`"chai"` != `"kai"`). English `-tune`/`-ture` keys as
  `"ch"` (`"fortune"` == `"forchun"`).
* **Lexicons are folded once and checked.** A spelling that folds onto two values or units
  raises `ValueError` at import, which guards against typos.

## Limitations

* Intent is keyword rules. Sarcasm, long complaints and unusual phrasing fall to OTHER or
  ENQUIRY. With an LLM, `extraction` may refine the intent.
* A product is not inherited across clauses. `"Lux 10 wala, aur 20 wala bhi 2 darjan"` gives a
  first line with no quantity and a second line `"20 wala"` without "Lux".
* `"Maggi do"` at the end of a clause reads as 2. That is usually right in orders, but it can
  be the verb.
* `"Parle ke saath Maggi 2 peti"` gives one line, `"parle maggi"`. The quantity's scope is
  unclear, so the matcher or the buyer resolves it.
* Sentence periods do not split lines (`"Parle G bhejna. Maggi bhi"` is one segment), because
  periods also appear in `"Rs."`, `"1.5"` and abbreviations.
* Item codes are recognised only in upper case (`MS-0457`, `SKU12345`).
* `QuantityMention.start/end` index into `normalize(text)`, not the raw text. `normalize`
  collapses newlines, so callers that need lines should split first.
* Returns, credit requests and complaints are not separate intents (see `Intent`).

## Examples

```python
>>> from thokdesk.parsing import parse_quantities, phonetic_key, resolve_quantity, rule_extract
>>> [(q.text, q.value, q.unit, q.price_point_paise) for q in parse_quantities("Maggi 12 wala box 3")]
[('12 wala', Decimal('12'), None, None), ('box 3', Decimal('3'), <UnitKind.INNER: 'inner'>, None)]
>>> resolve_quantity("dhai peti").value
Decimal('2.5')
>>> r = rule_extract("Kurkure 5 wala do (2) peti… nahi teen kar do")
>>> line = r.lines[0]
>>> line.product_text, line.quantity, line.unit, line.price_point_paise
('kurkure 5 wala', Decimal('3'), <UnitKind.CASE: 'case'>, 500)
>>> r.notes
["line 1: self-correction: kept 'teen'"]
>>> phonetic_key("Parle-G") == phonetic_key("parle ji")
True

```
