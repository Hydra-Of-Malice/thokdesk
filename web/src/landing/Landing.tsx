import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import Lenis from 'lenis'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'
import { ArrowUpRight } from 'lucide-react'
import { Wordmark } from '../components/Wordmark'
import { HeroDiagram } from './HeroDiagram'
import { Inputs } from './Inputs'
import { Pipeline } from './Pipeline'
import { Results } from './Results'
import { Haggle } from './Haggle'
import './landing.css'

gsap.registerPlugin(ScrollTrigger, useGSAP)

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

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
    body: 'The shop confirms the read-back, then the owner approves. Every step goes into a hash-chained log no one can quietly rewrite.',
    href: `${REPO}/blob/main/docs/adr/README.md`,
  },
]

const STACK = ['WhatsApp Cloud API', 'Sarvam Saaras v4', 'Whisper large-v3', 'Qwen3 on SIE', 'bge-m3', 'Qwen3-Reranker', 'Qwen3Guard', 'Postgres', 'Neo4j']

export default function Landing() {
  const root = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const lenis = new Lenis({ duration: 1.1, smoothWheel: true })
    lenis.on('scroll', ScrollTrigger.update)
    const raf = (time: number) => lenis.raf(time * 1000)
    gsap.ticker.add(raf)
    gsap.ticker.lagSmoothing(0)
    return () => {
      gsap.ticker.remove(raf)
      lenis.destroy()
    }
  }, [])

  useGSAP(
    () => {
      if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
      // The one load moment: headline resolves from blur, then the diagram panel rises.
      const tl = gsap.timeline({ defaults: { ease: 'expo.out' } })
      tl.from('.hero-title .hl', { opacity: 0, y: 18, filter: 'blur(10px)', duration: 1.1, stagger: 0.08 })
        .from('.hero-sub, .hero-ctas, .hero-note', { opacity: 0, y: 10, duration: 0.8, stagger: 0.06 }, '-=0.8')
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
          <nav aria-label="Sections">
            <a href="#how">How it works</a>
            <a href="#results">Results</a>
            <a href="#haggle">Haggling</a>
            <a href="#rules">Rules</a>
          </nav>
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
                <a href="#how" className="btn btn-lg btn-quiet">
                  See how it decides
                </a>
              </div>
            </div>
          </div>

          <div className="hero-stage">
            <HeroDiagram />
            <p className="hero-note">Synthetic example from the demo distributor. Click a message to replay it.</p>
          </div>
        </section>

        <div className="stack-strip" aria-label="What it runs on">
          <span className="stack-label">Runs on</span>
          <ul>
            {STACK.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </div>

        <Inputs />
        <Pipeline />
        <Results />
        <Haggle />

        <section className="ld-section" id="rules" aria-labelledby="rules-title">
          <div className="ld-head">
            <h2 id="rules-title">Four rules it never breaks.</h2>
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
          <p>
            Built for Infer-a-Thon by Superlinked and Geek Room, Track 1: Agentic businesses in India. थोक (thok) means wholesale. Demo data is
            synthetic.
          </p>
          <nav aria-label="Footer">
            <a href={REPO}>GitHub</a>
            <a href="/api/docs">API docs</a>
            <a href="/privacy">Privacy</a>
          </nav>
        </div>
      </footer>
    </div>
  )
}
