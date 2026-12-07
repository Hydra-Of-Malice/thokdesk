---
version: 1
slug: "web-src-landing"
primary_target: "web/src/landing"
related_targets: ["web/src/console","web/src/demo"]
---

# Surface: ThokDesk web (landing, live demo, owner console)

Mode: Persuade for `/` (landing) and `/demo`; Operate for `/console/*`.
Audience: Infer-a-Thon judges first (one to two minutes, must see the mechanism and believe it is real), the distributor owner second.
Constraints: keep every API-backed function; Devanagari must render well; synthetic data labelled.

## Direction contract

THESIS: A WhatsApp order becomes a priced, owner-approved order in front of you. The page is a working product diagram, not a story about one. Refuses the cream-and-serif "Indian heritage" costume and the condensed bill-book look the user rejected.

OWN-WORLD: User-pinned register of Bifrost/Maxim, Rainbrand, LiteLLM, Framer. Light neutral ground (#f6f6f4) with visible 1px structural rails and cells; white surfaces; true ink (#0a0a0a) for type and primary buttons; one accent, signal green (#0f9d58 family), reserved for approval and live state; red for holds, amber for questions. Geist Sans at 400–500 with tight tracking for display, Geist Mono only for data (ids, prices, confidence, timestamps), Noto Sans Devanagari for Hindi. Squared controls (6px radius), 1px borders, soft offset shadows only on floating UI. Big black rounded panels for the product diagram and the close.

STORY: In the first viewport a judge sees four kinds of shop messages flow into ThokDesk and come out as an order table with confidence, price basis and a pending Approve; they understand that numbers come from rules, unsure lines become questions, and the owner taps last. Then proof (held-out results including the misses), the price-band ruler, the rules it never breaks, and a link into the live demo.

FIRST VIEWPORT: Top: thin nav (mark + wordmark left, four section links centre, "Live demo" outline and "Open console" black button right). Left 5 columns: headline at ~68px Geist 500 "The WhatsApp order desk for Indian distributors.", one-sentence subhead, two buttons ("Try the live demo" black, "See how it decides" outline). Right 7 columns and running below the fold: a black rounded panel holding the signature diagram: four input nodes (Hinglish text, Hindi voice note, chit photo, PDF PO) wired by thick lines into a ThokDesk core chip, which feeds an order card (shop, lines, confidence bars, price basis, total) ending in a green Approve button that presses and flips to "Booked". Rails frame the whole viewport.

FORM: Canon at the user's references' craft level (user pinned; no concept roll). Seed key: none (user-pinned direction beats the roll).

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
