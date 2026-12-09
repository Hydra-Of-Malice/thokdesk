/**
 * The folders in .kiro/specs/, with one line each. Vite cannot read outside web/ reliably, so the
 * list is written out here. tests/scripts/test_judge_specs_list.py fails when it and the folders differ.
 */
export const SPECS: { slug: string; purpose: string }[] = [
  {
    slug: 'cost-per-order-estimate',
    purpose: 'An opt-in, labelled estimate of cost per order on /api/v1/stats, since SIE does not return billed units.',
  },
  {
    slug: 'demo-voice-sample',
    purpose: 'An offline fallback for the Hindi voice-note demo sample when no Sarvam key is available.',
  },
  {
    slug: 'judge-quickstart',
    purpose: 'This page: number, QR code and five steps for judges with 90 seconds.',
  },
  {
    slug: 'kiro-owner-agent',
    purpose: 'A read-only Kiro agent for the distributor that answers from the six MCP tools and cites order ids.',
  },
  {
    slug: 'kiro-showcase',
    purpose: 'The /kiro page: specs, steering, hooks and the custom agent from the real files, and a live playground for the six MCP tools.',
  },
  {
    slug: 'live-proof-strip',
    purpose: 'A "Live now" strip on the landing page showing API status, recent orders and last order time from live responses.',
  },
  {
    slug: 'pii-redaction-for-agents',
    purpose: 'Masks names, places and contact details before the read-only MCP server hands data to an outside agent.',
  },
  {
    slug: 'public-status-page',
    purpose: 'A public /status page with service checks, model timings and orders per day, all from live API responses.',
  },
  {
    slug: 'scheduled-demo-reset',
    purpose: 'A cron script and Render job that reset the public demo every six hours.',
  },
  {
    slug: 'shop-picker',
    purpose: 'A shop picker for the console, the /seller page and the WhatsApp seller menu, so each view follows one demo storefront.',
  },
]
