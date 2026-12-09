# Requirements: live-proof-strip

A slim "Live now" strip on the landing page, directly under the WhatsApp block, that shows the deployed desk working from live API responses only.

Terms: **health** is `GET /health`. **stats** is `GET /api/v1/stats?days=7`. **The strip** is the `LiveStrip` component in `web/src/landing/`.

- **REQ-1** WHEN the landing page renders, THE SYSTEM SHALL show the strip directly after the WhatsApp block and before the hero section.
- **REQ-2** WHEN health answers with status, mode, whatsapp and queue, THE SYSTEM SHALL show them as "API up · live mode · WhatsApp connected" (with the queue length), using the words that match the returned values.
- **REQ-3** WHEN health answers with a status other than ok, THE SYSTEM SHALL show that status as returned instead of "API up".
- **REQ-4** WHEN the health request fails, THE SYSTEM SHALL show "Live data unavailable" for the API figure and no zeros.
- **REQ-5** WHEN stats answers, THE SYSTEM SHALL show orders in the last 7 days, the WhatsApp count (`whatsapp`) and web chat count (`webchat`) from `mix.channel`, and the approved value from `value.approved.display`.
- **REQ-6** WHEN stats answers, THE SYSTEM SHALL show "Last order N minutes ago" from `last_order_at`, using the largest whole unit (minutes, hours, days), and "No orders yet" when `last_order_at` is null.
- **REQ-7** WHEN the stats request fails, THE SYSTEM SHALL show "Live data unavailable" for the order figures instead of zeros.
- **REQ-8** WHEN a channel key is absent from `mix.channel`, THE SYSTEM SHALL show it as 0 only while stats has answered; before stats answers it SHALL show a placeholder dash.
- **REQ-9** THE SYSTEM SHALL link the API figure to `/health`, the order figures to `/api/v1/stats?days=7`, and the strip's "Open console" link to `/console`.
- **REQ-10** WHILE the landing page is open, THE SYSTEM SHALL refetch health and stats every 60 seconds using react-query hooks in `web/src/lib/queries.ts`.
- **REQ-11** WHEN the user prefers reduced motion, THE SYSTEM SHALL show no pulsing or entry animation on the strip.
- **REQ-12** WHEN `business_stats` runs, THE SYSTEM SHALL return `last_order_at` as the ISO time of the newest stored order, or null when there is none.
- **REQ-13** THE SYSTEM SHALL use existing design tokens, add no dependencies, and invent no numbers or claims in the copy.
- **REQ-14** THE SYSTEM SHALL keep the word "password" out of anything the backend sends to WhatsApp (this feature adds no such text).
