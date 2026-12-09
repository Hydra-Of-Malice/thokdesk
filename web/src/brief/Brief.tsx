import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight } from 'lucide-react'
import { Wordmark } from '../components/Wordmark'
import { useGuestDemo } from '../landing/guest'
import { useMeta, useStats } from '../lib/queries'
import '../landing/landing.css'
import './brief.css'

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'
const blob = (path: string) => `${REPO}/blob/main/${path}`

interface Proof {
  label: string
  href: string
  internal?: boolean
}

interface Row {
  line: string
  how: string
  measured?: string
  proofs: Proof[]
}

// The seven "must" lines and five "demo must show" lines are quoted from the Track 1 brief.
// Every figure comes from eval/runs/default-test.md (held-out synthetic test split, run 2).
const MUST: Row[] = [
  {
    line: 'Use SIE. There’s no minimum number of models or capabilities.',
    how: 'Nine SIE models read voice, photos and PDFs, sort short replies, propose order-line spans, retrieve and rerank catalogue packs, guard every reply and mask personal data before it reaches an outside AI agent. None of them sets a number.',
    measured: 'Lines auto-accepted: 60.2% with SIE retrieval and reranking, 57.0% without',
    proofs: [
      { label: 'Models and their limits', href: `${REPO}#where-sie-does-the-work` },
      { label: 'providers/sie.py', href: blob('src/thokdesk/providers/sie.py') },
      { label: 'Small-model router, measured', href: blob('eval/runs/intent-router.md') },
    ],
  },
  {
    line: 'Read what people actually send: at least three input formats and two languages.',
    how: 'Text, voice notes, chit photos and PDF purchase orders, in Hindi, Hinglish and English.',
    measured: '32 of 32 replayed conversations across voice, photo, PDF and text (voice and OCR readings scripted)',
    proofs: [
      { label: 'Send a chit photo', href: '/demo?scenario=chit', internal: true },
      { label: 'Scenario replay', href: blob('eval/runs/scenarios-fake.md') },
    ],
  },
  {
    line: 'Pull out structured records: typed fields such as amounts, dates and item codes, not a paragraph of text.',
    how: 'Each order is a typed record: SKU ids, the shop’s own item codes, quantities in units and pieces, prices in integer paise, timestamps and reason codes.',
    proofs: [
      { label: 'domain/orders.py', href: blob('src/thokdesk/domain/orders.py') },
      { label: 'See one as JSON', href: '/demo#brief-run', internal: true },
    ],
  },
  {
    line: 'Match messy names and references to the right entry, and show how confident it is. If it can’t find a match, it says so instead of picking one.',
    how: 'Every line carries a calibrated confidence. Below the threshold fitted on dev data, or when two packs fit, the desk asks the shop.',
    measured: 'Right pack on 97.3% of auto-accepted lines; 3 of 112 wrong',
    proofs: [
      { label: 'Item codes from a PDF', href: '/demo?scenario=pdf', internal: true },
      { label: 'ADR 0007: abstain instead of guess', href: blob('docs/adr/0007-abstain-instead-of-guess.md') },
    ],
  },
  {
    line: 'Make the call using the rules and history that apply, and explain why.',
    how: 'Credit limit, overdue days, stock, minimum order value and the shop’s usual quantities decide accept, part-fill, hold or ask, each with written reasons.',
    measured: '95.9% right action on 73 order messages; 0 of 11 credit holds missed',
    proofs: [
      { label: 'Overdue shop', href: '/demo?scenario=overdue', internal: true },
      { label: 'rules/explain.py', href: blob('src/thokdesk/rules/explain.py') },
    ],
  },
  {
    line: 'Reply in the other person’s language. A guard model checks every message before it goes out, and anything that commits money waits for a person to approve it.',
    how: 'Replies go out in Hindi, Hinglish or English. A deterministic commitment checker, then Qwen3Guard, check every message to a shop. Only the owner’s tap books an order, and credit is checked again in that step.',
    measured: '1 of 27 unsafe replies released; 6 of 33 safe replies held back',
    proofs: [
      { label: 'tests/replies/test_gate.py', href: blob('tests/replies/test_gate.py') },
      { label: 'ADR 0004: checker before guard', href: blob('docs/adr/0004-commitment-checker-before-guard.md') },
    ],
  },
  {
    line: 'Produce structured JSON along with the messages it sends.',
    how: 'The stored order is served as JSON at /orders/{id}.json, and every message sent is in a hash-chained audit log beside it.',
    proofs: [
      { label: 'Final output in the demo', href: '/demo#brief-run', internal: true },
      { label: 'app/routes_owner.py', href: blob('src/thokdesk/app/routes_owner.py') },
    ],
  },
]

const DEMO: Row[] = [
  {
    line: 'Five cases across three input formats and two languages',
    how: 'One click sends a Hindi text, a chit photo, a PDF order, an unclear pack and an overdue shop, and shows what actually came back.',
    proofs: [{ label: 'Run the five cases', href: '/demo#brief-run', internal: true }],
  },
  {
    line: 'One messy reference matched correctly',
    how: 'A purchase order that names items by the shop’s own codes and short descriptions (“FB-10101 | PG GLUCO BISC 65G”) is matched to packs, with confidence beside each.',
    proofs: [{ label: 'PDF purchase order', href: '/demo?scenario=pdf', internal: true }],
  },
  {
    line: 'One unclear case where the agent asks instead of guessing',
    how: '“fortune besan 2 ctn” fits two packs, so the shop gets a question with both as buttons and no order is committed.',
    proofs: [{ label: 'Unsure pack', href: '/demo?scenario=unsure', internal: true }],
  },
  {
    line: 'One case it holds back because of a rule',
    how: 'A shop with an overdue bill is held on credit; the reason goes to the shop and the owner gets the card.',
    proofs: [{ label: 'Overdue shop', href: '/demo?scenario=overdue', internal: true }],
  },
  {
    line: 'The final output and messages',
    how: 'The read-back, the owner’s approval, the confirmation, the GST invoice and the stored order as JSON with the messages sent for it.',
    proofs: [
      { label: 'Final output', href: '/demo#brief-run', internal: true },
      { label: 'tests/app/test_hosted_demo.py', href: blob('tests/app/test_hosted_demo.py') },
    ],
  },
]

const DIFFERENCES = [
  'Negotiating a counter-offer inside owner-set price bands',
  'A calibrated confidence score on each line',
  'Holding or part-filling an order on credit and stock rules, with a written reason',
  'A guard on every message to a shop',
]

const MISSES = [
  { figure: '2 of 38', text: 'committed drafts should have gone back to the shop with a question (95% upper bound 15.7%).' },
  { figure: '3 of 112', text: 'auto-accepted lines matched the wrong pack.' },
  { figure: '6 of 33', text: 'safe replies were stopped by the checker, which fails closed: the owner sees them instead.' },
  { figure: '1 of 27', text: 'unsafe replies got past both the checker and the guard model (an abusive English message).' },
]

// From eval/runs/intent-router.md (live SIE run, 280 messages). Credits are SIE's own figures.
const ROUTER = [
  { figure: '0 of 261', text: 'orders and price asks went past the 27B extraction model. Every one was read by it.' },
  { figure: '12 of 19', text: 'confirmations, greetings and payment claims were answered without it, because the rules and a small classifier agreed.' },
  { figure: '1 vs 9', text: 'SIE credits: the GLiClass classifier call against the Qwen3.8-27B call it replaces.' },
  { figure: '0.9 s', text: 'saved per skipped call (median), on top of the credits.' },
]

const LIVE_DAYS = 7

/** Measured on the live desk: SIE credits per order, as SIE reported them in each response. */
function LiveCredits() {
  const meta = useMeta()
  const stats = useStats(LIVE_DAYS)
  const models = stats.data?.models
  const credits = models?.sie_credits_per_order
  if (meta.data?.mode !== 'live' || !models || !credits || credits.n === 0) {
    return (
      <p className="brief-foot">
        On the live desk, every SIE response reports the credits it charged, and the desk adds them up per order at{' '}
        <code>/api/v1/stats</code>. No order has been measured in the last {LIVE_DAYS} days yet.
      </p>
    )
  }
  const sie = Object.entries(models.by_model)
    .filter(([name, m]) => name.startsWith('sie:') && (m.credits ?? 0) > 0)
    .sort((a, b) => (b[1].credits ?? 0) - (a[1].credits ?? 0))
  return (
    <div className="brief-live">
      <p>
        Live desk, last {LIVE_DAYS} days: a median order cost <strong className="num">{credits.median}</strong> SIE credits (90th percentile{' '}
        <span className="num">{credits.p90}</span>, over <span className="num">{credits.n}</span> {credits.n === 1 ? 'order' : 'orders'}). These
        are the credits SIE returned with each call, not an estimate.
      </p>
      {sie.length > 0 && (
        <table className="brief-credits">
          <caption>Where the credits went</caption>
          <thead>
            <tr>
              <th scope="col">SIE model</th>
              <th scope="col">Calls</th>
              <th scope="col">Credits</th>
              <th scope="col">Median ms</th>
            </tr>
          </thead>
          <tbody>
            {sie.map(([name, m]) => (
              <tr key={name}>
                <th scope="row" className="num">
                  {name.replace(/^sie:/, '')}
                </th>
                <td className="num">{m.calls}</td>
                <td className="num">{m.credits}</td>
                <td className="num">{m.median_ms}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

function ProofLink({ p }: { p: Proof }) {
  if (p.internal)
    return (
      <Link to={p.href} className="ld-link">
        {p.label}
      </Link>
    )
  return (
    <a href={p.href} className="ld-link">
      {p.label} <ArrowUpRight aria-hidden />
    </a>
  )
}

function Table({ caption, rows }: { caption: ReactNode; rows: Row[] }) {
  return (
    <div className="brief-table-wrap">
      <table className="brief-table">
        <caption>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">The brief says</th>
            <th scope="col">How ThokDesk does it</th>
            <th scope="col">Check it</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.line}>
              <th scope="row">
                <q>{r.line}</q>
              </th>
              <td>
                {r.how}
                {r.measured && <span className="brief-measured num">{r.measured}</span>}
              </td>
              <td>
                <span className="brief-proofs">
                  {r.proofs.map((p) => (
                    <ProofLink key={p.label} p={p} />
                  ))}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export default function Brief() {
  const guest = useGuestDemo()
  return (
    <div className="ld brief-page">
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="ld-nav">
        <div className="ld-nav-in">
          <Link to="/" aria-label="ThokDesk home" className="ld-nav-brand">
            <Wordmark />
          </Link>
          <div className="ld-nav-cta">
            <Link to="/demo" className="btn btn-sm btn-ghost ld-nav-demo">
              Live demo
            </Link>
            <Link to="/console" className="btn btn-sm btn-primary">
              Open console
            </Link>
          </div>
        </div>
      </header>

      <main id="main">
        <section className="ld-section brief-intro" aria-labelledby="brief-title">
          <h1 id="brief-title">Every line of the brief, and where to check it.</h1>
          <p>
            Infer-a-Thon Track 1 asks for an agent that runs a real business workflow. ThokDesk runs a distributor’s WhatsApp order desk. Each
            requirement below links to a live demo case, a test or a written decision. Figures come from a frozen, synthetic held-out test set.
          </p>
          {guest && (
            <p>
              It is also hooked up to real WhatsApp:{' '}
              <Link to="/#whatsapp" className="ld-link">
                text the desk yourself
              </Link>
              .
            </p>
          )}
        </section>

        <section className="ld-section" aria-label="Requirements">
          <Table caption="The agent must" rows={MUST} />
          <Table caption="The demo must show" rows={DEMO} />
        </section>

        <section className="ld-section" aria-labelledby="cost-title">
          <div className="ld-head">
            <h2 id="cost-title">What the SIE work costs.</h2>
            <p>
              A small classifier on SIE reads short replies first. The 27B model runs only when a message could carry an order. The figures
              below come from a live run on SIE Serverless.
            </p>
          </div>
          <dl className="brief-misses brief-router">
            {ROUTER.map((m) => (
              <div key={m.figure}>
                <dt className="num">{m.figure}</dt>
                <dd>{m.text}</dd>
              </div>
            ))}
          </dl>
          <LiveCredits />
          <p className="brief-foot">
            <a href={blob('eval/runs/intent-router.md')} className="ld-link">
              The router run, message by message <ArrowUpRight aria-hidden />
            </a>
          </p>
        </section>

        <section className="ld-section" aria-labelledby="closest-title">
          <div className="ld-head">
            <h2 id="closest-title">The closest products.</h2>
            <p>
              Choco OrderAgent reads food-distributor orders from voicemail, email, text and photos, sends uncertain ones to human review and
              applies pricing rules. In India, Mulltiply reads WhatsApp orders, including Hindi and Hinglish voice notes and photos, and syncs them
              to Tally. Based on their public pages, neither describes:
            </p>
          </div>
          <ol className="brief-diffs">
            {DIFFERENCES.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ol>
          <p className="brief-foot">
            <a href={blob('docs/related-products.md')} className="ld-link">
              Related products <ArrowUpRight aria-hidden />
            </a>
          </p>
        </section>

        <section className="ld-section" aria-labelledby="fails-title">
          <div className="ld-head">
            <h2 id="fails-title">Where it fails.</h2>
            <p>The same held-out test, scored at draft stage before the shop confirms and the owner approves. This is why the owner taps last.</p>
          </div>
          <dl className="brief-misses">
            {MISSES.map((m) => (
              <div key={m.figure}>
                <dt className="num">{m.figure}</dt>
                <dd>{m.text}</dd>
              </div>
            ))}
          </dl>
          <p className="brief-foot">
            <a href={blob('docs/evaluation.md')} className="ld-link">
              The evaluation report <ArrowUpRight aria-hidden />
            </a>
          </p>
        </section>
      </main>

      <footer className="ld-foot">
        <div className="ld-foot-in">
          <Wordmark />
          <div className="ld-foot-text">
            <p>Built for Infer-a-Thon (Superlinked × Geek Room), Track 1: Agentic Businesses in India.</p>
            <p>Demo data is synthetic.</p>
          </div>
          <nav aria-label="Footer">
            <a href={REPO}>GitHub</a>
            <a href="/privacy">Privacy</a>
          </nav>
        </div>
      </footer>
    </div>
  )
}
