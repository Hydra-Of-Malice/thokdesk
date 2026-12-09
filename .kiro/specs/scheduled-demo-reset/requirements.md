# Requirements: scheduled-demo-reset

## Background

`POST /api/v1/demo/reset` exists and works. It is off unless `DEMO_RESET_TOKEN` is set, and
it requires that token as a Bearer token. Nothing calls it on a schedule yet, so the public
demo drifts as judges use it. This feature wires up a cron script and a Render cron job so
the demo resets itself every six hours.

## User stories

**US-1 — Reset script**
As a CI operator or cron runner,
I want a standard-library-only Python script that calls the reset endpoint,
so that the demo can be reset from any environment with no extra dependencies.

**US-2 — Scheduled reset on Render**
As the ThokDesk deployment operator,
I want a Render cron job that calls the reset script every six hours,
so that the public demo is never more than six hours stale.

**US-3 — Token safety**
As a security-conscious operator,
I want the reset script to never print or expose the bearer token,
so that it cannot appear in cron logs or CI output.

**US-4 — Resilience to cold starts**
As the ThokDesk deployment operator,
I want the script to retry once after 30 seconds when the server returns a connection error
or a 5xx response (the free/standard Render instance may be waking up),
so that an occasional cold start does not cause a failed reset.

**US-5 — Documented configuration**
As a developer setting up a new environment,
I want `THOKDESK_URL` documented in `.env.example` and in the README section that covers the
demo reset,
so that I know what to set when running the script locally or in a new deployment.

---

## Acceptance criteria (EARS form)

**REQ-1** WHEN `scripts/demo_reset.py` is run with `DEMO_RESET_TOKEN` set and the endpoint
returns HTTP 200, THE SYSTEM SHALL print the JSON response body and exit with code 0.

**REQ-2** WHEN `scripts/demo_reset.py` is run and the endpoint returns HTTP 4xx, THE SYSTEM
SHALL print the status code, print no token value anywhere in its output, and exit with
code 1.

**REQ-3** WHEN `scripts/demo_reset.py` encounters a connection error or a 5xx response on
the first attempt, THE SYSTEM SHALL wait 30 seconds and retry exactly once; if the retry
also fails, it SHALL exit with code 1.

**REQ-4** WHEN `scripts/demo_reset.py` is run, THE SYSTEM SHALL never include the value of
`DEMO_RESET_TOKEN` in any output written to stdout or stderr.

**REQ-5** WHEN `THOKDESK_URL` is not set, THE SYSTEM SHALL default to
`https://thokdesk.onrender.com`.

**REQ-6** WHEN `render.yaml` is applied as a Render Blueprint, THE SYSTEM SHALL include a
cron job named `thokdesk-demo-reset` that runs `scripts/demo_reset.py` every 6 hours in the
`singapore` region with `DEMO_RESET_TOKEN` marked `sync: false`.

**REQ-7** WHEN `render.yaml` is read by a developer, THE SYSTEM SHALL carry a comment
stating that the API service needs the same `DEMO_RESET_TOKEN` environment variable.

**REQ-8** WHEN `scripts/demo_reset.py` is imported as a module, THE SYSTEM SHALL expose the
core request logic as a callable function so that tests can monkeypatch `urllib` without
running the script as a subprocess.

**REQ-9** WHEN `.env.example` is read by a new developer, THE SYSTEM SHALL include
`THOKDESK_URL` with a comment explaining its purpose if it is not already present.

**REQ-10** WHEN the README section covering `DEMO_RESET_TOKEN` is read, THE SYSTEM SHALL
include a description of the cron job and the `scripts/demo_reset.py` script.
