# Seed data: a synthetic Delhi FMCG distributor

**Everything in this folder is synthetic.** It exists so ThokDesk can be built, tested and demonstrated without any real business's data.

- **Brand names** (Parle-G, Maggi, Surf Excel, Fortune and so on) appear only as product labels, the way a distributor's rate card would show them. ThokDesk has no affiliation with, endorsement from or data from any brand owner.
- **Every number is invented:** MRPs, list prices, slabs, MOQs, customer overrides, landed costs, margins, stock levels, invoices and purchase quantities. Do not use any of them as real market prices.
- **HSN codes and GST rates** are indicative, following the post-22-Sep-2025 (GST 2.0) slabs: most food and personal care at 5%, detergents at 18%, carbonated sugary drinks at 40%, salt nil. Verify them before any real use.
- **Shops, contact names and areas** are fictional. WhatsApp ids sit in the clearly fake `91999990xxxx` range.
- **No scraped catalogue data** (for example BigBasket, JioMart or Kaggle dumps) was used. Product names and pack sizes were typed by hand.

## Files

| File | Contents |
|---|---|
| `world.json` | Distributor name and the business date (`today` = 2026-12-07) |
| `catalogue.json` | 157 SKUs in 14 categories, with pack hierarchy, HSN, GST and Hinglish/Devanagari aliases |
| `customers.json` | 30 customers: 24 kirana shops (one in Ghaziabad, GST state 09), 2 wholesalers, 2 modern-trade stores with buyer item codes, 1 unverified and 1 blocked sender |
| `price_book.json` | Standard-retail and wholesale lists (per case and per piece), quantity slabs, MOQs, customer overrides (one expired) and pricing policy |
| `costs.json` | **Secret** landed costs and minimum margins. They live only inside the pricing engine and the eval scorer; never send them to an LLM or a customer |
| `stock.json` | Stock per SKU; some are deliberately low or out of stock |
| `invoices.json` | The credit ledger: clean shops, four well-overdue shops, one shop over its limit, one defaulter |
| `histories.json` | Usual SKUs, median and max quantities, and learned shop slang for four shops |

## Regenerate

```bash
.venv/Scripts/python.exe scripts/make_world.py          # seed 7, writes this folder
```

Generation is deterministic: the same seed always produces byte-identical files. The tests check that this folder matches `generate_world(7)`.
