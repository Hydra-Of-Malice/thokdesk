# Troubleshooting

| Symptom | What to check |
| --- | --- |
| The frontend loads but the console or chat fails | Start `uv run thokdesk serve`. The Vite dev server defaults to an API on port 8000. Set `VITE_PROXY_TARGET` if you changed the backend address, then restart Vite. |
| The owner console returns `401` | Use the value of `OWNER_DASHBOARD_TOKEN`. The React console sends it as a Bearer token. The server-rendered owner pages use it as the HTTP Basic password. |
| Owner routes return `503` on a live installation | Set `OWNER_DASHBOARD_TOKEN` and restart the backend. Owner auth requires a configured token when the service talks to WhatsApp, paid models or Neo4j. |
| A browser on another origin cannot use the API | Add its origin to `CORS_ALLOW_ORIGINS` on the backend. Check `VITE_API_BASE` and `VITE_EVENTS_BASE` before rebuilding the frontend. |
| Starting in live mode fails or the first reply takes a long time | Verify `SIE_API_KEY` and `SARVAM_API_KEY` in the backend environment. Run `uv run thokdesk warm-up` to warm the live provider models. |
| Meta dashboard tests arrive but shop messages do not | Check the app's publish status, the `messages` subscription and the test recipients. Use the [WhatsApp setup and error table](setup.md#whatsapp-troubleshooting) for the transport checks. |
| The owner stops getting WhatsApp approval cards | Check the provider's 24-hour messaging window. The owner can send a message to reopen it, review drafts in the console, or configure the [Meta approval template](setup.md#owner-approval-notification-template). |
| A reply never arrives | Check **Guard** and the owner API's outbound failure list. Review the health metrics and server logs using the server's request ID. |

Sources include [Vite proxy setup](../web/vite.config.ts), [browser API configuration](../web/src/lib/api.ts), [owner authentication](../src/thokdesk/app/security.py) and the [app's observability notes](../src/thokdesk/app/README.md).
