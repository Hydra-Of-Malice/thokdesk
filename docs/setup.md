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
3. Copy the **phone number ID** and a **system-user access token** into `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_ACCESS_TOKEN`. Copy the app secret into `WHATSAPP_APP_SECRET`, the WhatsApp Business Account ID into `WHATSAPP_BUSINESS_ACCOUNT_ID`, and the Meta developer app ID into `WHATSAPP_APP_ID`.
4. Deploy the server (see below) and set the webhook URL to `https://<host>/webhook/whatsapp`, with `WHATSAPP_VERIFY_TOKEN`. Subscribe to `messages` and link the WABA to the app with `uv run thokdesk whatsapp subscribe`.
5. In the Meta app's Basic settings, set the privacy policy URL to `<server>/privacy` and the data deletion URL to `<server>/data-deletion`; set `PRIVACY_CONTACT_EMAIL` so both pages show a contact address. Meta needs these before the app can be published, and an unpublished app receives only test webhooks from the dashboard.
6. Set `OWNER_WA_ID` to the owner's number. The owner can send "hi" to open the 24-hour window for interactive approval cards. To alert the owner when that window is closed, configure the approval notification template below.
7. Map the demo phones onto synthetic shops in `var/demo_contacts.json`. The `var/` folder is git-ignored, so real numbers never reach the repository:

   ```json
   {"C001": "9198XXXXXXXX", "C002": "9197XXXXXXXX"}
   ```

   Keys are `customer_id` values from `data/seed/customers.json`; values are country code plus number, digits only. Every number must also be on the test number's recipient list (step 2), or Meta answers with error 131030. A number that is not mapped is treated as an unknown sender and only gets the enquiry reply.
8. Set `OWNER_DASHBOARD_TOKEN` to a long random string. The `/owner` dashboard and `/chat` ask for it as the HTTP Basic password (any user name). A server that talks to WhatsApp or paid models refuses to open those pages until it is set. For a public demo on synthetic data, set `OWNER_LOGIN=false` instead: every owner page, the web chat and the owner API open with no password, so anyone can approve orders and use model calls.

### Owner approval notification template

In WhatsApp Manager, register a utility template such as `order_waiting` in English (`en`) that uses one positional body parameter. Use a sample value such as `ORD-0042` when submitting the template for approval.

> Order {{1}} is waiting for your approval in ThokDesk. Open the owner dashboard to review it.

Set `WHATSAPP_OWNER_TEMPLATE=order_waiting` and `WHATSAPP_OWNER_TEMPLATE_LANG=en` after Meta approves it. ThokDesk supplies the order ID as the body parameter. The owner reviews the order in the dashboard. An empty template name disables this notification.

### WhatsApp troubleshooting

When the webhook receives dashboard tests but real messages are missing, check that the Meta app
is published. An unpublished Meta app receives only the test webhooks sent from its dashboard.
Verify that the webhook subscribes to `messages`, then subscribe the WABA to the app associated with
the access token. Run these commands with the deployed WhatsApp settings:

```bash
uv run thokdesk whatsapp subscribe
uv run thokdesk whatsapp health
```

The first command posts to `/{waba_id}/subscribed_apps`. The second checks that
`WHATSAPP_APP_ID` is in the WABA's subscribed apps and shows sending health for the WABA and the
phone number. The owner API at `GET /api/v1/whatsapp/health` returns the same summary. The owner
can review failed message deliveries at `GET /api/v1/outbound/failures`.

| Meta code | Meaning | What to do |
|---|---|---|
| 131031 | Business account locked | Verify the business in Meta Business Manager and resolve the account or phone issues reported by the health command. Request a review in Meta if the account stays locked. |
| 141006 | Payment method missing or invalid | Add or update the payment method for the WABA in Meta's billing settings. |
| 141010 | Business verification required | Complete business verification in Meta Business Manager and check that it has been approved. |
| 131000 | Incomplete business profile when reported by the health check | Fill in the missing WhatsApp business profile fields in WhatsApp Manager, then run the health command again. Use Meta's description and solution for other occurrences of this code. |
| 131030 | Recipient outside the test number's allowed list | Add and verify the recipient in the Meta app's WhatsApp API Setup. |
| 131047 | The 24-hour customer service window has closed | Ask the shop to send `hi` to open a new window, or use an approved template. |

## Run on WhatsApp with the Twilio sandbox

The Twilio WhatsApp Sandbox lets a small group test ThokDesk on WhatsApp while Meta business
verification is pending. It uses a shared sandbox number.

1. Create a Twilio account. In the Twilio Console, open **Messaging → Try it out → Send a
   WhatsApp message**. Note the sandbox number, the `join <code>` phrase, the Account SID and
   the Auth Token.
2. Set these environment variables on the ThokDesk service in Render. Deploy the service after
   saving them.

   | Variable | Value |
   |---|---|
   | `WHATSAPP_PROVIDER` | `twilio` |
   | `TWILIO_ACCOUNT_SID` | Account SID for the sandbox |
   | `TWILIO_AUTH_TOKEN` | Auth Token for the same account |
   | `TWILIO_WHATSAPP_FROM` | The sandbox address, for example `whatsapp:+14155238886` |
   | `TWILIO_STATUS_CALLBACK_URL` | `https://<host>/webhook/twilio/status` to receive outbound failures (optional) |
   | `PUBLIC_BASE_URL` | `https://<host>`, matching the origin Twilio calls, when a proxy changes the request host or scheme (optional) |
   | `OWNER_WA_ID` | Owner's WhatsApp number with country code, digits only |
   | `OWNER_DASHBOARD_TOKEN` | Owner dashboard password, generated by Render for a Blueprint deploy |
   | `THOKDESK_PROVIDER_MODE` | `fake` for a demo without SIE or Sarvam keys |

3. In the Twilio sandbox settings, set **When a message comes in** to
   `https://<host>/webhook/twilio` with method **POST**. Set the **Status callback URL** to
   `https://<host>/webhook/twilio/status` with method **POST**.
4. Every tester, including the owner, must send `join <code>` to the sandbox number before
   exchanging messages with the desk. Register each shop tester's WhatsApp number in the
   owner dashboard or map it to a synthetic shop as described in the Meta setup above.
5. Each tester should send a message to open their 24-hour WhatsApp service window. Free-form
   replies and approval cards can reach that tester during this window. When it closes, the
   tester can send a new message to reopen it. Owner approval template alerts are available
   only on the Meta transport.

The sandbox displays reply buttons and lists as numbered text choices. Reply with the number shown
next to the choice, or with its title when only one pending option matches. Choices expire after
12 hours and become stale when the order advances to a new version.

## 4. Deploy

`render.yaml` is a Render Blueprint: one Docker web service (Standard instance, Singapore) and one
Render Postgres database (Basic 256 MB). The Blueprint sets `autoDeploy: false`, so trigger a
manual deploy in Render after each merge. The free tier sleeps, which causes slow first replies and
duplicate webhooks, so do not use it for WhatsApp. The Starter instance also works for a demo.

1. In Render, choose **New > Blueprint** and select this repository. Render reads `render.yaml`.
2. Enter the values marked `sync: false`: `SIE_API_KEY`, `SIE_BASE_URL`, `SARVAM_API_KEY`, the
   WhatsApp settings, `OWNER_WA_ID` and, once the frontend is deployed, `CORS_ALLOW_ORIGINS`.
   Set `THOKDESK_PROVIDER_MODE` to `fake` for a demo without keys, or `live` once the SIE and
   Sarvam keys are entered; live mode without `SIE_API_KEY` stops at startup and the health
   check fails. Leave `NEO4J_URI` empty to keep the in-memory graph. Render generates the HMAC secrets,
   `WHATSAPP_VERIFY_TOKEN` and `OWNER_DASHBOARD_TOKEN`.
3. Deploy. `DATABASE_URL` comes from the database; a `postgres://` URL is mapped to psycopg at
   startup and the tables are created on first start.
4. Check the deployed service end to end. Copy `OWNER_DASHBOARD_TOKEN` from the service's
   Environment page, then run:

   ```bash
   OWNER_DASHBOARD_TOKEN=... uv run python scripts/smoke_deploy.py https://<service>.onrender.com
   ```

   It sends one web-chat order as a known shop, waits for the reply, checks that the order is
   stored and reads every owner API. Exit status 0 means every step passed.
5. Set the webhook URL for your selected WhatsApp transport. Follow the Meta or Twilio setup
   steps above.

The public address is `https://thokdesk.pallabdas.me`: the `thokdesk-web` static site in
`render.yaml`, reached through a CNAME in Namecheap DNS. It serves the frontend in `web/` and
rewrites the API, web chat, owner pages, webhooks and legal pages to the `thokdesk` service, so
both the frontend and the server-rendered pages answer on one domain. Point Meta and Twilio
webhooks at either this domain or the `onrender.com` address of the API service.

The `Dockerfile` works on other hosts too. It installs the `postgres` and `graph` extras.

## Optional Neo4j purchase graph

The owner insights API uses an in-memory graph by default. To persist it in Neo4j, run
`uv sync --extra graph` and configure the connection in `.env`.

| Variable | Default | Purpose |
|---|---|---|
| `NEO4J_URI` | empty | Neo4j connection URI, such as `bolt://localhost:7687` or an Aura `neo4j+s://` URI. Leave empty for the in-memory graph. |
| `NEO4J_USER` | empty | Neo4j account user. Omit both credentials for an authentication-disabled database. |
| `NEO4J_PASSWORD` | empty | Neo4j account password. |
| `NEO4J_DATABASE` | empty | Database name. Leave empty to use the server's default for the account. |

Set `OWNER_DASHBOARD_TOKEN` to use the owner routes with Neo4j configured. Give the Neo4j account
read and write access and permission to create uniqueness constraints. Use a separate database
for each ThokDesk installation. The first graph request or approval loads the seed histories and
approved orders. To rebuild it on demand, send `POST /api/v1/insights/resync` with the owner token.
See [purchase graph](../src/thokdesk/graph/README.md) for the metrics and live test command.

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
