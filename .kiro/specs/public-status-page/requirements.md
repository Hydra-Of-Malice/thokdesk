# Requirements: public-status-page

A public `/status` page, like a production status page, built only from live API responses.

Terms: **health** is `GET /health`. **meta** is `GET /api/v1/meta`. **stats** is `GET /api/v1/stats?days=7`. **The page** is `StatusPage` in `web/src/status/`.

- **REQ-1** WHEN a visitor opens `/status`, THE SYSTEM SHALL render the page without a sign-in, with the landing header and footer pattern.
- **REQ-2** WHEN health answers, THE SYSTEM SHALL show the API check with `status`, `mode` (live or fake), whether WhatsApp is configured, the kill switch state and the queue depth, each as returned.
- **REQ-3** WHEN health answers with a status other than `ok`, THE SYSTEM SHALL show that status as returned, and its `error` text when present.
- **REQ-4** WHEN the health request fails, THE SYSTEM SHALL mark the API check "Unreachable" and show no zero values.
- **REQ-5** WHEN meta answers, THE SYSTEM SHALL show the WhatsApp demo check as on with its display number when `guest_demo.enabled` is true, and as off when it is false. WHEN meta fails, THE SYSTEM SHALL say the demo state could not be read.
- **REQ-6** WHILE the page renders in the browser, THE SYSTEM SHALL show the website check as "Up".
- **REQ-7** WHEN stats answers with `models.by_model` entries, THE SYSTEM SHALL list each model key with its calls and median milliseconds, plus `models.failed_calls` and the `readback_seconds` count, median and p95.
- **REQ-8** WHEN `by_model` is empty or `models` is absent, THE SYSTEM SHALL show "no calls measured yet", and for a null median or p95 SHALL show "not measured".
- **REQ-9** WHEN stats answers, THE SYSTEM SHALL list orders per day for the 7 days of `per_day`, as a CSS bar list scaled to the largest day, with the count in text on each row. THE SYSTEM SHALL NOT add a chart library. Stats already carries `per_day[].orders`, so no backend field is added.
- **REQ-10** WHEN stats fails, THE SYSTEM SHALL say the model and order figures are unavailable instead of showing zeros.
- **REQ-11** THE SYSTEM SHALL link GitHub Actions CI (`https://github.com/Hydra-Of-Malice/thokdesk/actions`), `/api/docs` and `/brief`.
- **REQ-12** WHILE the page is open, THE SYSTEM SHALL refetch health, meta and stats every 30 seconds and show "checked N s ago" counted from the last successful or failed check, updated each second.
- **REQ-13** THE SYSTEM SHALL show a "Status" link next to "Brief" in the landing header.
- **REQ-14** THE SYSTEM SHALL label the data as synthetic demo data where order counts appear, use existing design tokens, add no dependencies, invent no numbers or claims, and show no animation under reduced motion.
- **REQ-15** THE SYSTEM SHALL keep the word "password" out of anything the backend sends to WhatsApp (this feature adds no such text).
