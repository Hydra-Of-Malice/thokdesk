# Design: shop-picker

## Backend

- `src/thokdesk/app/storefronts.py` owns `Storefront`, `STOREFRONTS`, `storefront_by_key`, `sku_in_storefront`, `storefronts_of`, `order_value_in`, `filter_orders_by_storefront` and `storefront_param` (key to Storefront, else HTTP 422). `demo_menu.py` imports and re-exports them, so existing imports keep working.
- `order_storefronts` table (`order_id` String(32) primary key, `storefront` String(32)), created by `metadata.create_all`. `Store.set_order_storefront` updates, then inserts, with one IntegrityError retry (as `put_menu_session`). `order_storefront` and `order_storefronts` read.
- `pipeline.owner_card` guest branch: `menu.note_order` returns the `Storefront`; its key goes to `store.set_order_storefront`. `DemoMenu.shop_of` looks in sessions and then in the store. Sellers get a pushed card only if `Session.seller_shop` is `""` or in the order's storefronts.
- Filtering is done in Python after loading (volumes are small). `order_summary(order, world, recorded=None)` adds `storefronts`; list routes pass `store.order_storefronts(ids)` so recorded wins.
- `business_stats(runtime, days, now, storefront=None)`: orders are filtered with the same helper and each order's value is the sum of its lines in the storefront's categories. Counts, status mix, lines, top SKUs and per-day figures follow the filtered orders. Model call stats, `blocked_replies` and `last_order_at` stay desk-wide (documented in the docstring).
- `/meta` adds `storefronts`.

## WhatsApp

New mode `SELLER_SHOP`. `Session.seller_shop: str | None` (None: not chosen, "": all shops), dumped and loaded with a default of None. Flow: passcode or "Seller" tap, then if `seller_shop is None` ask (`seller_shop_text`), else dashboard. A choice of "0".."5" sets the shop and shows the dashboard. In SELLER mode "shop" or button `demo:shop` goes back to the question. The dashboard summary has a "Change shop" button. EXIT still goes to the role menu.

## Web

- `web/src/console/shop.tsx`: `ShopProvider`, `useShop`. URL first, then localStorage; `setShop` writes both.
- `Layout.tsx`: native `<select>` in the header; wraps the console in `ShopProvider`.
- `lib/queries.ts`: hooks add `storefront` and the shop to query keys.
- `ShopNote` component for the distributor-wide pages. `StorefrontTags` pill in order rows when the view is "All shops".
- `Seller.tsx`: chips after the code gate, choice in `thokdesk.sellerShop`.
