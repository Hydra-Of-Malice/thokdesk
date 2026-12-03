# `thokdesk.data`: the synthetic distributor

Builds the `World` every other module decides against: a Delhi FMCG distributor with a catalogue,
customers, a price book, stock, a credit ledger and purchase histories. Everything is synthetic;
see `data/seed/README.md` for the disclaimer.

```python
from thokdesk.data import generate_world, load_world, write_world

world = generate_world(seed=7)  # deterministic
write_world(world, "data/seed")  # one pretty JSON file per part
assert load_world("data/seed") == world
```

`scripts/make_world.py` regenerates `data/seed/` and refuses to write if `world_problems(world)`
finds anything wrong.

## What is in the world (seed 7)

| Part | Contents |
|---|---|
| Catalogue | 157 SKUs in 14 categories, 553 aliases (Hinglish, misspellings, Devanagari, shop slang). Near-twins on purpose: Parle-G ₹5/₹10/₹20 and Gold, Maggi 70 g to 840 g, Lifebuoy ₹10 vs 100 g, Lay's flavours by colour, Dettol Original vs Cool, Fortune soya vs mustard vs sunflower |
| Pack hierarchy | pieces per case, plus inner (dabba) or strip (ladi) where they exist |
| Tax | indicative HSN codes and GST 2.0 rates (5% most food and personal care, 18% detergent, 40% carbonated drinks, nil salt) |
| Customers | 30: 24 kirana shops (one in Ghaziabad with GST state code 09), 2 wholesalers, 2 modern-trade stores with their own item codes, 1 unknown and 1 blocked sender. Mixed languages, credit limits and credit days. WhatsApp ids `91999990xxxx` (fake range) |
| Price book | standard-retail and wholesale lists per case and per piece, slabs at 10/50/100 cases (wholesale 50/100), 28 MOQs, 8 customer overrides (one expired), the agent band and MOV policy |
| Costs (SECRET) | landed cost and minimum margin per SKU and unit; the floor is `landed × (1 + margin)` |
| Stock | 9 low and 5 out-of-stock SKUs, some reserved stock |
| Ledger | 86 invoices: clean shops, four shops 42 to 59 days overdue, one shop over its limit with nothing overdue, one defaulter |
| Histories | 28 shops: usual SKUs with median and max quantities; learned slang for C001, C002, C004, C006 |

The Monaco Classic 75 g line reproduces the research worked example: case list ₹130, slabs
₹128.50 / ₹127.50 / ₹126.50 at 10 / 50 / 100 cases, MOQ 5 cases, landed ₹122 with a 2% minimum
margin (floor about ₹124.44), MRP cap ₹144 per case.

## Files

| File | Role |
|---|---|
| `spec.py` | `CategorySpec`, `SkuSpec`, `family_id` |
| `catalogue_food.py`, `catalogue_grocery.py`, `catalogue_home.py` | the hand-written SKU specs |
| `catalogue.py` | specs to `Sku` / `Catalogue` |
| `customers.py` | customer specs, fake WhatsApp ids, buyer codes |
| `pricing.py` | price lists, slabs, MOQs, overrides, secret costs |
| `activity.py` | stock, invoices, histories |
| `generate.py` | `generate_world(seed)`, with one RNG stream per part so changing one part never reshuffles another |
| `io.py` | `write_world` / `load_world` |
| `checks.py` | `world_problems`, `alias_conflicts` and the other consistency checks |

## Invariants the checks enforce

- Every reference resolves (SKUs in prices, stock, invoices, histories; customers in overrides).
- No alias is shared by two SKUs, equals another SKU's name, is a bare category word, or is
  shorter than 3 characters (after `parsing.normalize`).
- No price exceeds MRP; every SKU has case and piece prices; the agent band never reaches the
  floor, so an AGENT counter can never be below cost plus margin.
- WhatsApp ids are all in the fake range.
