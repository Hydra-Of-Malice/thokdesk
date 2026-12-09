# Tasks: shop-picker

- [x] **T-1** Read steering, `demo_menu.py`, pipeline menu code, routes, `queries.py`, `Layout.tsx`, `queries.ts` (REQ-1 to REQ-24)
- [x] **T-2** Write `app/storefronts.py`; move `STOREFRONTS` there and re-export from `demo_menu` (REQ-1, REQ-9)
- [x] **T-3** Add the `order_storefronts` table and store methods (REQ-2, REQ-3)
- [x] **T-4** Record the storefront in `owner_card`; `note_order` returns the Storefront; `shop_of` falls back to the store (REQ-2, REQ-3)
- [x] **T-5** Add `storefront` filter and `storefronts` field to orders, queue, stock, catalogue, seller, stats; add `storefronts` to meta (REQ-4 to REQ-11)
- [x] **T-6** Add the seller shop question, `seller_shop` session field, dashboard filter, change-shop path and push filter (REQ-12 to REQ-17)
- [x] **T-7** Write backend tests and update the seller helpers in existing tests (REQ-1 to REQ-17)
- [x] **T-8** Write `shop.tsx`, the header select and the query hooks (REQ-18 to REQ-20)
- [x] **T-9** Add the distributor-wide note and the storefront tags (REQ-21, REQ-22)
- [x] **T-10** Add the `/seller` chips (REQ-23)
- [x] **T-11** Add the spec to the README table and `web/src/judge/specs.ts`; run `check_kiro_specs.py` (REQ-24)
- [x] **T-12** Run pytest, ruff, `npm run build`, `npm run lint`; fix failures (REQ-24)
