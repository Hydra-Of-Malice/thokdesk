# User guide

## Send and approve a demo order

1. Open the [live demo](https://thokdesk.pallabdas.me/demo), or open `/demo` on your local React frontend. Use the owner token from the demo host if prompted.
2. Select a shop on the left and choose a sample message or type your own. Try `lifebuoy 10 wala 1 peti, maggi masala 70 gram 3 peti` as Sharma General Store.
3. Check the desk's reply for the products, pack sizes, quantities and total. If the desk asks about an ambiguous pack, select the intended option.
4. Confirm the read-back as the shop. Review the resulting draft on the right as the owner and choose **Approve order** or **Reject**. Approval rechecks the shop's credit before booking.
5. Open the order in the full console to review the original message and audit trail. If the owner changes an order's lines before approval, the desk sends a new read-back for shop confirmation.

See the [hosted walkthrough](demo.md) for credit holds, partial fills and negotiation examples.

## Find your way around the console

| Page | What you can do |
| --- | --- |
| **Today** | See pending work, recent activity and 30-day figures. |
| **Approvals** | Review the original message, matched products, prices and confidence scores. Approve or reject drafts. |
| **Orders** | Open an order to see versions, line edits and its audit trail. Record dispatch and delivery. |
| **Shops** | Review credit terms, unpaid bills, usual items and phrases a shop has taught the desk. |
| **Stock** | Search the catalogue, see free and reserved quantities, and adjust stock. |
| **Money** | Review GST invoices and payment claims, record receipts, manage follow-ups and export invoices. |
| **Insights** | See quiet shops, products bought together, recommendations and sales shares. |
| **Restock** | Review supplier purchase drafts and record receipts against approved drafts. |
| **Guard** | Review blocked replies and system health. |
| **Settings** | Edit price and order rules or pause outgoing replies. |

The [frontend route list](../web/README.md) gives the exact paths. The FastAPI views at `/chat` and `/owner` also work without the React frontend.

## Terms used at the desk

| Term | Meaning |
| --- | --- |
| Chit | A handwritten slip listing what the shop wants to buy. |
| Kirana | A neighbourhood grocery shop. |
| Peti, dabba, darjan | Case, box and dozen. A product's pack sizes determine how many pieces to fulfil. |
| Khata or udhaar | The shop's credit ledger or outstanding credit. |
| MRP, MOQ and MOV | Maximum retail price, minimum order quantity and minimum order value. |
| Part-fill | A draft offering only the available quantity, with the shortfall shown to the buyer. |
