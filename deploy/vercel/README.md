# Vercel front door

This Vercel project serves the ThokDesk API on a custom domain (`thokdesk.pallabdas.me`). It has
no build. Every path is rewritten to the Render web service at `https://thokdesk.onrender.com`,
which does all the work.

Deploy it from this folder:

```bash
vercel deploy deploy/vercel --prod --yes
```

Notes:

- The custom domain is attached to this Vercel project and points at Vercel with a CNAME in
  Namecheap DNS. The Render service keeps its `onrender.com` address.
- Use the Render address for the WhatsApp webhook. It reaches the service without a second hop.
- Through the proxy, every caller reaches Render from Vercel's addresses. The per-client login
  throttle therefore counts them together.
