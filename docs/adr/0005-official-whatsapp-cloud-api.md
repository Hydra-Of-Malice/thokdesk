# 0005: Use the official WhatsApp Cloud API directly

**Status:** accepted, 3 Dec 2026

## Context
Unofficial libraries (Baileys, whatsapp-web.js, WPPConnect) are against WhatsApp's terms, and their own READMEs warn that numbers can be banned. Meta's Cloud API offers a free test number that can message up to five verified recipients, which is enough for a live demo. Its webhooks are retried for up to seven days and can arrive more than once or out of order. Media URLs expire after five minutes.

## Decision
- Call the Graph API with `httpx` through a small client in `thokdesk.channels.whatsapp`. We control retries, error mapping and idempotency ourselves. `pywa` (MIT) is the documented alternative if we need more features.
- Verify `X-Hub-Signature-256` on every webhook.
- Return 200 at once, then process in a per-sender serial worker.
- Claim each `wamid` once (`Store.claim_message`) and download media immediately.
- Sign interactive button ids with HMAC, including the order id and version, so a tap on an old read-back can't approve a changed order.
- Keep a web-chat fallback (same pipeline) and a recorded video in case the live channel fails on demo day.

## Consequences
- The owner must message the business number within 24 hours before approval cards can be sent without a template. Otherwise we need an approved utility template, which should be submitted by 5 Dec.
- Production use needs business verification and INR billing (from 1 Jan 2027).
