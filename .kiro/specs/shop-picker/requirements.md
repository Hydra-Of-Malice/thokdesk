# Requirements: shop-picker

Let a person choose which demo storefront (sharma, gupta, agarwal, bansal, mittal) they look at, in the owner console, on `/seller` and in the WhatsApp seller menu.

Terms: **storefront** is an entry of `STOREFRONTS` (a name and a set of catalogue categories of the one distributor). An order **belongs to** a storefront when the storefront was recorded for it, else when at least one line has a SKU whose category is in the storefront's categories. A mixed order can belong to two storefronts. Lines with no matched SKU are ignored. **Shop context** is the console's chosen storefront key, or null for all shops.

## Definition and storage

- **REQ-1** WHEN the system decides which storefronts an order belongs to, THE SYSTEM SHALL return the recorded storefront alone if one is recorded, else every storefront that has a line with a SKU in its categories, ignoring lines with no matched SKU (`storefronts_of`).
- **REQ-2** WHEN a guest order reaches the sellers after the buyer picked a storefront on WhatsApp, THE SYSTEM SHALL record the storefront key for the order in the `order_storefronts` table.
- **REQ-3** WHEN the desk restarts, THE SYSTEM SHALL still report the storefront recorded for an order, and WHEN an order is in no menu session, `DemoMenu.shop_of` SHALL fall back to the stored record.

## API

- **REQ-4** WHEN `GET /api/v1/orders` is called with `storefront=KEY`, THE SYSTEM SHALL return only orders belonging to that storefront, with `total` equal to the filtered count and `offset` and `limit` applied after filtering.
- **REQ-5** WHEN `GET /api/v1/queue` is called with `storefront=KEY`, THE SYSTEM SHALL return only queue orders belonging to that storefront.
- **REQ-6** WHEN `GET /api/v1/stats` is called with `storefront=KEY`, THE SYSTEM SHALL count only orders belonging to that storefront and value each order as the sum of its lines in that storefront's categories.
- **REQ-7** WHEN `GET /api/v1/stock` or `GET /api/v1/catalogue` is called with `storefront=KEY`, THE SYSTEM SHALL return only SKUs in that storefront's categories.
- **REQ-8** WHEN `GET /api/v1/marketplace/seller` is called with `storefront=KEY`, THE SYSTEM SHALL return only guest orders belonging to that storefront.
- **REQ-9** IF `storefront` is not a known key, THEN THE SYSTEM SHALL answer 422.
- **REQ-10** THE SYSTEM SHALL add `storefronts` (the names of the storefronts the order belongs to) to every order summary row in the orders, queue and seller responses.
- **REQ-11** WHEN `GET /api/v1/meta` is called, THE SYSTEM SHALL return `storefronts` as a list of `{key, name, blurb}` in `STOREFRONTS` order, and keep `distributor`.

## WhatsApp seller

- **REQ-12** WHEN a seller enters the right passcode, or opens the seller menu without a chosen shop, THE SYSTEM SHALL ask which shop they run, listing "0. All shops" and "1" to "5" with the storefront names.
- **REQ-13** WHEN the seller picks a shop, THE SYSTEM SHALL store the choice in the session (`seller_shop`, empty for all shops), keep it across restarts, and show the dashboard of that storefront's guest orders only, whose first line names the shop.
- **REQ-14** WHEN a stored session has no `seller_shop`, THE SYSTEM SHALL load it as "not chosen yet" and ask the shop question.
- **REQ-15** WHEN a seller in the seller menu sends SHOP (or taps the "Change shop" button), THE SYSTEM SHALL ask the shop question again.
- **REQ-16** WHEN a new guest order is pushed to sellers, THE SYSTEM SHALL send it only to sellers whose `seller_shop` is empty or one of the order's storefronts.
- **REQ-17** THE SYSTEM SHALL keep every seller's right to approve or reject any guest order, and send all new WhatsApp texts as kind "menu" without the word "password".

## Web

- **REQ-18** WHEN the console opens, THE SYSTEM SHALL read the shop context from the `?shop=KEY` URL query, else from `localStorage` `thokdesk.shop`, and mirror every change into both.
- **REQ-19** WHEN the header renders, THE SYSTEM SHALL show a select with "All shops: <distributor>" and the storefront names from `meta.storefronts`, truncated with an ellipsis on narrow screens.
- **REQ-20** WHEN a shop is chosen, THE SYSTEM SHALL send `storefront=KEY` from the queue, orders, stats, stock, catalogue and seller hooks, and include the shop in their query keys so a switch refetches.
- **REQ-21** WHILE a shop is chosen, on the distributor-wide pages (Money, Shops, Insights, Restock, Guard, Audit, Settings, Tally, Payment follow-ups), THE SYSTEM SHALL show "Shows all shops. This page covers the whole distributor."
- **REQ-22** WHILE the view is "All shops", THE SYSTEM SHALL show each order's storefront tags in Orders, the queue and Today's "Next in line".
- **REQ-23** WHEN the `/seller` code gate is passed, THE SYSTEM SHALL show chips "All shops" and the storefronts, filter by the choice and remember it in `localStorage` `thokdesk.sellerShop`.
- **REQ-24** THE SYSTEM SHALL use existing design tokens, add no dependencies, and show only figures from API responses, saying plainly when a value is missing.
