# Owner JSON API

A frontend uses the owner API under `/api/v1`. Send `Authorization: Bearer <OWNER_DASHBOARD_TOKEN>`. Allow its origin with `CORS_ALLOW_ORIGINS`. Interactive docs are at `/api/docs`.

| Area | Routes |
|---|---|
| Orders | list, detail, versions, approval queue, approve or reject, edit lines, dispatch, deliver |
| Shops | list, detail with credit ledger, create, edit, block, credit terms, taught phrases |
| Catalogue and stock | items with live stock, stock levels, stock adjustments |
| Money | GST invoices, payments, payment claims from shops (confirm or reject), overdue payment reminders in the shop's language (or a call task for the owner past 30 days) |
| Billing export | approved invoices as Tally Prime import XML (plus a masters file) or CSV for Marg and Excel, each invoice exported once |
| Insights | items bought together, recommendations per shop, dormant shops, brand and category share |
| Replenishment | purchase-order drafts from demand: create, approve, reject, receive |
| Settings | pricing policy, rules policy, kill switch |
| Live | `/audit` with paging, `/events` (server-sent events), `/stats`, `/outbound/blocked`, `/outbound/failures`, `/whatsapp/health`, `/ops/metrics` |

The full route table is in [src/thokdesk/app/README.md](../../src/thokdesk/app/README.md#routes).
