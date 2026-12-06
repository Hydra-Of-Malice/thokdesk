# Setup

## 1. Run offline (no keys needed)

```bash
uv sync                      # installs Python 3.12 dependencies into .venv
cp .env.example .env         # THOKDESK_PROVIDER_MODE=fake
uv run pytest
uv run thokdesk serve        # open http://localhost:8000/chat and http://localhost:8000/owner
```

In `fake` mode, every model step uses a deterministic stand-in from `thokdesk.providers.fakes`. The web chat at `/chat` behaves like WhatsApp and runs the same pipeline.

## 2. Use the real models

Set these in `.env`:

| Variable | Where to get it |
|---|---|
| `THOKDESK_PROVIDER_MODE=live` | |
| `SIE_API_KEY` | console.superlinked.com (SIE Serverless) |
| `SARVAM_API_KEY` | dashboard.sarvam.ai |

SIE Serverless models can take a few minutes to start cold (LightOnOCR took about 3 minutes in testing). Run `uv run thokdesk warm-up` 20–30 minutes before a demo; it makes one tiny call per model and prints the latencies.

`uv run python scripts/smoke_live.py` makes one small live call to each provider and reports what worked.

## 3. Go live on WhatsApp (Meta Cloud API test number)

1. Create a Meta developer app of type **Business**, then add the **WhatsApp** product. This gives you a free test number.
2. Under *API Setup*, add up to **5 recipient numbers**: the demo phones, plus one or two slots for judges. Each recipient confirms a code sent over WhatsApp.
3. Copy the **phone number ID** and a **system-user access token** into `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_ACCESS_TOKEN`. Copy the app secret into `WHATSAPP_APP_SECRET`.
4. Deploy the server (see below) and set the webhook URL to `https://<host>/webhook/whatsapp`, with `WHATSAPP_VERIFY_TOKEN`. Subscribe to `messages`.
5. Set `OWNER_WA_ID` to the owner's number. **The owner must send "hi" to the business number** at the start of each demo day. Approval buttons can only be sent inside WhatsApp's 24-hour window, unless an approved utility template is used.
6. Map the demo phones onto synthetic shops in `var/demo_contacts.json`. The `var/` folder is git-ignored, so real numbers never reach the repository:

   ```json
   {"C001": "9198XXXXXXXX", "C002": "9197XXXXXXXX"}
   ```

   Keys are `customer_id` values from `data/seed/customers.json`; values are country code plus number, digits only. Every number must also be on the test number's recipient list (step 2), or Meta answers with error 131030. A number that is not mapped is treated as an unknown sender and only gets the enquiry reply.
7. Set `OWNER_DASHBOARD_TOKEN` to a long random string. The `/owner` dashboard and `/chat` ask for it as the HTTP Basic password (any user name). A server that talks to WhatsApp or paid models refuses to open those pages until it is set.

## 4. Deploy

`render.yaml` describes a Render web service. Use the Starter instance: the free tier sleeps, which causes slow first replies and duplicate webhooks. Use Postgres in production by setting `DATABASE_URL` and installing the `postgres` extra. A `Dockerfile` is included for other hosts.

## Secrets

`.env` and `var/` are git-ignored. Never commit keys or real phone numbers. Use long random values for `BUTTON_HMAC_SECRET`, `OFFER_HMAC_SECRET` and `OWNER_DASHBOARD_TOKEN`.

## Running the tests on PostgreSQL

The store and app tests run on SQLite by default. To run them on PostgreSQL as well (CI does both):

```bash
docker run -d --name thokdesk-pg -e POSTGRES_USER=thokdesk -e POSTGRES_PASSWORD=thokdesk \
  -e POSTGRES_DB=thokdesk -p 55439:5432 postgres:16
uv sync --extra postgres
THOKDESK_TEST_DATABASE_URL=postgresql+psycopg://thokdesk:thokdesk@127.0.0.1:55439/thokdesk \
  uv run pytest tests/orders tests/app
```

## Logs

`thokdesk serve --log-format json` (or `THOKDESK_LOG_FORMAT=json`, set in `render.yaml`) writes one JSON object per line. Every line written during an HTTP request carries its `request_id`, which is also returned as the `X-Request-ID` header (a caller's own `X-Request-ID` is kept). After 10 failed owner logins in 5 minutes a client address gets `429` with `Retry-After`.
