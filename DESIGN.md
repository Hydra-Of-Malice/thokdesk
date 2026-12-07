# ThokDesk design system

The frontend in `web/` sits in the register of Bifrost (getmaxim.ai), Rainbrand, LiteLLM and Framer, by the owner's choice: a neutral light ground with visible structure, true ink, one signal-green accent, Geist type at regular and medium weights, and black rounded panels where the product itself is shown. Tokens live in `web/src/styles/base.css`; components in `web/src/components/ui.css`.

## Colour

| Token | Value | Use |
|---|---|---|
| `--paper` | `#f6f6f4` | Page ground |
| `--paper-2` | `#efefec` | Subtle fills, tracks, hover |
| `--sheet` | `#ffffff` | Cards, tables, inputs |
| `--rule` / `--rule-strong` | `#e2e2de` / `#cfcfca` | Hairlines, rails, input borders |
| `--ink` / `--ink-2` / `--ink-3` | `#0a0a0a` / `#4b4b50` / `#75757c` | Text and the primary button |
| `--carbon` | `#0a7f46` | The one accent: Approve, live, success. Never decoration |
| `--accent-bright` | `#22c55e` | Live dots and wires on black panels only |
| `--carbon-night` | `#0a0a0a` | Black panels (hero diagram, closing panel) |
| `--khata` | `#cc3328` | Holds, overdue, refusals, errors |
| `--haldi` | `#d99a00` (text `#8a6100`) | Questions to the shop, low stock |

Colour strategy is restrained: ink and greys carry the page, green appears only where the owner approves or something is live, red and amber only for state.

## Type

- **Geist Variable** for everything, 400 for text and 500 for headings and figures. Large headings track tight: −0.045em at display size, −0.03 to −0.04em at section size, −0.01em at 15–18px.
- **Geist Mono Variable** only for data: order and SKU ids, amounts in tables, percentages, timestamps, badge counts.
- **Noto Sans Devanagari Variable** joins through the font stack, so Hindi in shop messages and the wordmark tile renders without a second voice.
- Scale (1.25): 12, 13, 15, 18, 24, 32, 44, 64px. Body 15px, secondary 13px, meta 12px. Display max 4.35rem.

## Shape and depth

- Radii: 6px controls, 10px cards and panels, 16px section containers, 28px black panels.
- Borders are 1px. Shadows are soft and offset: `--shadow-1` on resting cards, `--shadow-2` on floating UI, `--shadow-3` on black panels and toasts.
- Structure is drawn, not decorated: the landing page sits between two 1px rails at the container edges, sections end in full-width hairlines, and grouped content shares one bordered container split by internal rules instead of separate cards.

## Components

- **Buttons** (`.btn`): 30/36/44px, 6px radius. `primary` is black, `approve` is green and reserved for approval, `danger` is red text on white, `quiet` is white with a border, `ghost` has no border.
- **Status tag**: 24px pill with a 6px dot; the "Needs your tap" state pulses softly.
- **Tags**: 22px, 6px radius, tinted fill per state.
- **Confidence**: a 36×4px bar plus the percentage in mono. No rings.
- **Tabs**: segmented control, 28px items on a `--paper-2` track.
- **Tables**: header row `#fafaf9`, 12px grey medium labels, hairline rows, numbers in mono.
- **Approval mark**: a green pill with a drawn check, "Approved / Shop notified on WhatsApp", that resolves from blur when the owner approves.
- **Shop messages**: always in the sans, inside a chat-bubble surface (4px top-left corner), never in a serif or italic.

## Motion

One authored moment per surface. On the landing page the headline resolves from blur and the diagram panel rises once; after that the diagram loops its own demonstration (message lights up, wire draws, stages tick, lines land, Approve presses to "Booked"). Scroll motion is limited to the step rail filling in the "How it decides" section, with Lenis smoothing. Easing is exponential ease-out (`--ease-out`); no bounce. Everything respects `prefers-reduced-motion`.

## Refused

Serif or condensed display faces, cream grounds, indigo glows, perforated or ruled-paper surfaces, coloured left borders on cards, eyebrow labels above headings, progress rings, gradient text, decorative grid backgrounds, and monospace used as a costume for labels.
