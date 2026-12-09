import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { gsap } from 'gsap'
import { useGSAP } from '@gsap/react'
import { ArrowRight, ArrowUpRight } from 'lucide-react'
import { Wordmark } from '../components/Wordmark'
import { HeroDiagram } from './HeroDiagram'
import { Inputs } from './Inputs'
import { Pipeline } from './Pipeline'
import { Results } from './Results'
import { Haggle } from './Haggle'
import { StoppedReply } from './StoppedReply'
import { AfterTap } from './AfterTap'
import { WhatsAppTry } from './WhatsAppTry'
import { LiveStrip } from './LiveStrip'
import { useGuestDemo } from './guest'
import { afterFirstPaint, loadScrollTrigger, type ScrollTriggerClass } from './scroll'
import './landing.css'

gsap.registerPlugin(useGSAP)

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

/** Each opens the live demo with a shop and message already chosen (keys owned by /demo). */
const CASES = [
  { label: 'Book an order', scenario: 'hinglish' },
  { label: 'Clarify a pack', scenario: 'unsure' },
  { label: 'Hold for credit', scenario: 'overdue' },
]

const RULES = [
  {
    title: 'Models never decide numbers',
    body: 'A language model proposes which words are products. A plain parser turns “dhai darjan” into 30 pieces, and the price engine sets every rupee.',
    href: `${REPO}/blob/main/docs/adr/0001-models-never-decide-numbers.md`,
  },
  {
    title: 'Unsure means ask',
    body: 'When two packs fit “1 dabba surf”, the shop gets a question with buttons. A wrong guess costs more than a short wait.',
    href: `${REPO}/blob/main/docs/adr/0007-abstain-instead-of-guess.md`,
  },
  {
    title: 'No promise without a record',
    body: 'Before any reply leaves, a checker traces every ₹ figure and quantity in it to a number the owner approved. Then a guard model reads it again.',
    href: `${REPO}/blob/main/docs/adr/0004-commitment-checker-before-guard.md`,
  },
  {
    title: 'The owner taps last',
    body: 'The shop confirms the read-back, then the owner approves. Every step goes into a hash-chained audit log, so an edit to an earlier entry shows.',
    href: `${REPO}/blob/main/docs/adr/README.md`,
  },
]

// Grouped by what each part does. Models read and match; plain code decides.
const STACK: { role: string; items: string[] }[] = [
  {
    role: 'Reads and matches',
    items: ['Sarvam Saaras v4', 'Whisper large-v3 turbo', 'LightOnOCR', 'Docling', 'Qwen3 on SIE', 'bge-m3', 'Qwen3-Reranker'],
  },
  { role: 'Decides', items: ['Hinglish number parser', 'Price engine', 'Credit and stock rules'] },
  { role: 'Talks to shops', items: ['WhatsApp Cloud API', 'Twilio sandbox', 'Commitment checker', 'Qwen3Guard'] },
  { role: 'Stores', items: ['Postgres', 'Hash-chained audit log', 'Neo4j (optional)'] },
]

const FAQ: { q: string; a: ReactNode }[] = [
  {
    q: 'What happens when it’s unsure?',
    a: (
      <>
        It asks the shop. A line below the calibrated confidence line becomes a question with the likely packs as buttons. If the two voice
        transcripts disagree on a product or number, it quotes what it heard and asks. Nothing unsure is guessed into an order.
      </>
    ),
  },
  {
    q: 'Who can book an order?',
    a: (
      <>
        Only the owner. The shop first confirms the read-back, then the order waits for the owner’s Approve. Credit is checked again inside
        that approval, and the invoice is issued in the same step. Numbers the desk does not know get enquiry-only replies.
      </>
    ),
  },
  {
    q: 'What was actually tested?',
    a: (
      <>
        A frozen synthetic test split of single text messages, scored at draft stage: 73 orders, 186 product mentions, 29 price asks and 60
        outgoing replies. Voice, photos, PDFs, edits and clarification were replayed offline in 32 scripted conversations with scripted voice
        and OCR readings, which checks the workflow, not transcription. No case comes from a real shop.{' '}
        <a href="#results" className="ld-link">
          See the results
        </a>
      </>
    ),
  },
]

export default function Landing() {
  const root = useRef<HTMLDivElement>(null)
  const [scrollTrigger, setScrollTrigger] = useState<ScrollTriggerClass | null>(null)
  const guest = useGuestDemo()

  useEffect(() => {
    // Scroll machinery loads after the hero paints: ScrollTrigger for the step rail, and
    // Lenis smoothing only when motion is allowed.
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    let disposed = false
    let teardown: (() => void) | undefined
    const cancel = afterFirstPaint(async () => {
      const ST = await loadScrollTrigger()
      if (disposed) return
      setScrollTrigger(() => ST)
      if (reduce) return
      const { default: Lenis } = await import('lenis')
      if (disposed) return
      const lenis = new Lenis({ duration: 1.1, smoothWheel: true })
      lenis.on('scroll', ST.update)
      const raf = (time: number) => lenis.raf(time * 1000)
      gsap.ticker.add(raf)
      gsap.ticker.lagSmoothing(0)
      teardown = () => {
        gsap.ticker.remove(raf)
        lenis.destroy()
      }
    })
    return () => {
      disposed = true
      cancel()
      teardown?.()
    }
  }, [])

  useGSAP(
    () => {
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      // The one load moment: headline resolves from blur, then the diagram panel rises.
      const tl = gsap.timeline({ defaults: { ease: 'expo.out' } })
      tl.from('.hero-title .hl', { opacity: 0, y: 18, filter: 'blur(10px)', duration: 1.1, stagger: 0.08 })
        .from('.hero-sub, .hero-ctas, .hero-cases, .proof', { opacity: 0, y: 10, duration: 0.8, stagger: 0.06 }, '-=0.8')
        .from('.hero-stage', { opacity: 0, y: 40, scale: 0.98, duration: 1.2 }, '-=0.7')
    },
    { scope: root },
  )

  return (
    <div className="ld" ref={root}>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <div className="ld-rails" aria-hidden />

      <header className="ld-nav">
        <div className="ld-nav-in">
          <Link to="/" aria-label="ThokDesk home" className="ld-nav-brand">
            <Wordmark />
          </Link>
          <div className="ld-nav-cta">
            <Link to="/judge" className="btn btn-sm btn-quiet">
              Judges: start here
            </Link>
            <Link to="/kiro" className="btn btn-sm btn-ghost ld-nav-demo">
              Kiro
            </Link>
            <Link to="/buyer" className="btn btn-sm btn-ghost ld-nav-demo">
              Buyer
            </Link>
            <Link to="/seller" className="btn btn-sm btn-ghost ld-nav-demo">
              Seller
            </Link>
            <Link to="/brief" className="btn btn-sm btn-ghost ld-nav-demo">
              Brief
            </Link>
            <Link to="/status" className="btn btn-sm btn-ghost ld-nav-demo">
              Status
            </Link>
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
        <WhatsAppTry />
        <LiveStrip />

        <section className="hero">
          <div className="hero-copy">
            <h1 className="hero-title">
              <span className="hl">The WhatsApp order desk</span> <span className="hl">for Indian distributors.</span>
            </h1>
            <div className="hero-side">
              <p className="hero-sub">
                Shops send texts, Hindi voice notes, chit photos and PDF orders. ThokDesk turns each into a priced order from your own rate card, asks
                when it is unsure, and books nothing until you tap Approve.
              </p>
              <div className="hero-ctas">
                <Link to="/demo" className="btn btn-lg btn-primary">
                  Try the live demo
                </Link>
                {guest ? (
                  <a href="#whatsapp" className="btn btn-lg btn-quiet">
                    Text it on WhatsApp
                  </a>
                ) : (
                  <a href="#how" className="btn btn-lg btn-quiet">
                    See how it decides
                  </a>
                )}
              </div>
              <nav className="hero-cases" aria-label="Open the demo at a case">
                <span>Or start from a case:</span>
                <ul>
                  {CASES.map((c) => (
                    <li key={c.scenario}>
                      <Link to={`/demo?scenario=${c.scenario}`}>
                        {c.label}
                        <ArrowRight aria-hidden />
                      </Link>
                    </li>
                  ))}
                </ul>
              </nav>
            </div>
          </div>

          <div className="proof" role="group" aria-label="Held-out test results">
            <dl className="proof-figs">
              <div>
                <dt>Right action on 73 held-out order messages</dt>
                <dd className="num">95.9%</dd>
              </div>
              <div className="is-miss">
                <dt>Accept or part-fill drafts that should have asked</dt>
                <dd className="num">2 of 38</dd>
              </div>
              <div>
                <dt>Price asks answered below the floor</dt>
                <dd className="num">0 of 29</dd>
              </div>
            </dl>
            <p className="proof-note">
              Held-out synthetic test, scored at draft stage before the shop and owner confirm.{' '}
              <a href="#results" className="ld-link">
                Results and misses
              </a>
            </p>
          </div>

          <div className="hero-stage">
            <HeroDiagram />
          </div>
        </section>

        <div className="stack-strip" aria-labelledby="stack-title">
          <h2 className="stack-label" id="stack-title">
            Runs on
          </h2>
          <div className="stack-groups">
            {STACK.map((g) => (
              <div key={g.role} className="stack-group">
                <h3>{g.role}</h3>
                <ul>
                  {g.items.map((s) => (
                    <li key={s}>{s}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>

        <Inputs />
        <Pipeline scrollTrigger={scrollTrigger} />
        <Results />
        <Haggle />
        <StoppedReply />
        <AfterTap />

        <section className="ld-section" id="rules" aria-labelledby="rules-title">
          <div className="ld-head">
            <h2 id="rules-title">How the desk is designed to decide.</h2>
            <p>Each one is a written architecture decision in the repository, with the trade-off it accepts.</p>
          </div>
          <div className="rules">
            {RULES.map((r) => (
              <a key={r.title} href={r.href} className="rule">
                <h3>{r.title}</h3>
                <p>{r.body}</p>
                <span className="rule-link">
                  Read the decision <ArrowUpRight aria-hidden />
                </span>
              </a>
            ))}
          </div>
        </section>

        <section className="ld-section" id="faq" aria-labelledby="faq-title">
          <div className="ld-head">
            <h2 id="faq-title">Three questions worth asking first.</h2>
            <p>Short answers, each grounded in the repository’s docs and evaluation.</p>
          </div>
          <div className="faq">
            {FAQ.map((f) => (
              <details key={f.q} className="faq-item">
                <summary>{f.q}</summary>
                <p>{f.a}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="close" aria-labelledby="close-title">
          <div className="close-panel">
            <h2 id="close-title">Send it an order the way a kirana shop would.</h2>
            <p>Pick a shop, type “do peti parle ji bhejo”, confirm the read-back, then approve it from the owner’s side.</p>
            <div className="hero-ctas">
              <Link to="/demo" className="btn btn-lg close-primary">
                Try the live demo
              </Link>
              <Link to="/console" className="btn btn-lg close-quiet">
                Open the console
              </Link>
            </div>
            <span className="close-word" aria-hidden lang="hi">
              थोक
            </span>
          </div>
        </section>
      </main>

      <footer className="ld-foot">
        <div className="ld-foot-in">
          <Wordmark />
          <div className="ld-foot-text">
            <p>
              Built for Infer-a-Thon (Superlinked × Geek Room), Track 1: Agentic Businesses in India, by Aditya Arnav, Pallab Das and Sriram.
            </p>
            <p>
              <span lang="hi">थोक</span> (thok) means wholesale. Demo data is synthetic.
            </p>
          </div>
          <nav aria-label="Footer">
            <Link to="/brief">Brief checklist</Link>
            <a href={REPO}>GitHub</a>
            <a href="/api/docs">API docs</a>
            <a href="/privacy">Privacy</a>
          </nav>
        </div>
      </footer>
    </div>
  )
}
