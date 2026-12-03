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

SIE Serverless models can take a few minutes to start cold. Run `uv run thokdesk warm-up` 20–30 minutes before a demo.

## 3. Go live on WhatsApp (Meta Cloud API test number)

1. Create a Meta developer app of type **Business**, then add the **WhatsApp** product. This gives you a free test number.
2. Under *API Setup*, add up to **5 recipient numbers**: the demo phones, plus one or two slots for judges. Each recipient confirms a code sent over WhatsApp.
3. Copy the **phone number ID** and a **system-user access token** into `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_ACCESS_TOKEN`. Copy the app secret into `WHATSAPP_APP_SECRET`.
4. Deploy the server (see below) and set the webhook URL to `https://<host>/webhook/whatsapp`, with `WHATSAPP_VERIFY_TOKEN`. Subscribe to `messages`.
5. Set `OWNER_WA_ID` to the owner's number. **The owner must send "hi" to the business number** at the start of each demo day. Approval buttons can only be sent inside WhatsApp's 24-hour window, unless an approved utility template is used.

## 4. Deploy

`render.yaml` describes a Render web service. Use the Starter instance: the free tier sleeps, which causes slow first replies and duplicate webhooks. Use Postgres in production by setting `DATABASE_URL` and installing the `postgres` extra. A `Dockerfile` is included for other hosts.

## Secrets

`.env` is git-ignored. Never commit keys. Use long random values for `BUTTON_HMAC_SECRET` and `OFFER_HMAC_SECRET`.
