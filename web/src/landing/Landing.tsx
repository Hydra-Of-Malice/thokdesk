import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import Lenis from 'lenis'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'
import '@fontsource/kalam/400.css'
import { Wordmark } from '../components/Wordmark'
import { HeroDemo } from './HeroDemo'
import { Arrivals } from './Arrivals'
import { Pipeline } from './Pipeline'
import { Fold } from './Fold'
import { Haggle } from './Haggle'
import './landing.css'

gsap.registerPlugin(ScrollTrigger, useGSAP)

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

const PHRASES = [
  'bhaiya 2 peti parle ji 5 wala',
  'दो पेटी पारले और ढाई दर्जन वो साबुन वाला',
  '100 carton 116 lagao',
  'Please send 10 CTN Maggi 70g',
  'ek dabba surf bhi',
  'पिछला वाला ही भेज दो',
  'udhaar next week de denge',
  'rate thoda kam karo bhai',
  'PO attached, deliver by Friday',
  'teen peti hide n seek',
]

export default function Landing() {
  const root = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (reduce) return
    const lenis = new Lenis({ duration: 1.15, smoothWheel: true })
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
      const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      if (reduce) return
      // One load sequence: the headline sets like type on a press, line by line.
      gsap.from('.hero-line > span', {
        yPercent: 110,
        duration: 1.1,
        ease: 'expo.out',
        stagger: 0.09,
        delay: 0.1,
      })
      gsap.from('.hero-sub, .hero-ctas, .hero-hindi', { opacity: 0, y: 14, duration: 0.8, ease: 'power3.out', stagger: 0.08, delay: 0.55 })
      gsap.from('.hero-threads path', { strokeDashoffset: 900, duration: 2.4, ease: 'power2.inOut', stagger: 0.03 })
    },
    { scope: root },
  )

  return (
    <div className="landing" ref={root}>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="nav">
        <Link to="/" aria-label="ThokDesk home">
          <Wordmark light />
        </Link>
        <nav aria-label="Sections">
          <a href="#arrivals">Orders</a>
          <a href="#how">How it decides</a>
          <a href="#proof">Proof</a>
          <a href="#haggle">Haggling</a>
        </nav>
        <div className="nav-cta">
          <Link to="/demo" className="nav-link">
            Live demo
          </Link>
          <Link to="/console" className="btn btn-primary btn-sm">
            Open the desk
          </Link>
        </div>
      </header>

      <main id="main">
        <section className="hero">
          <svg className="hero-threads" viewBox="0 0 1440 820" preserveAspectRatio="none" aria-hidden>
            {Array.from({ length: 22 }, (_, i) => {
              const y = 40 + i * 36
              return <path key={i} d={`M-20 ${y} C 380 ${y}, 620 ${410 + (i - 11) * 6}, 900 ${420 + (i - 11) * 3}`} />
            })}
          </svg>
          <div className="hero-copy">
            <p className="hero-hindi serif" lang="hi">
              थोक का हिसाब, बिना अंदाज़े के।
            </p>
            <h1 className="hero-title">
              <span className="hero-line">
                <span>Every WhatsApp order,</span>
              </span>
              <span className="hero-line">
                <span>read and priced.</span>
              </span>
              <span className="hero-line hero-line-quiet">
                <span>Sent only on your tap.</span>
              </span>
            </h1>
            <p className="hero-sub">
              ThokDesk reads the texts, Hindi voice notes, chit photos and PDF orders your shops send. It prices them from your own rate card, checks
              credit and stock, and asks the shop when it is unsure. Nothing that commits money goes out until you approve.
            </p>
            <div className="hero-ctas">
              <Link to="/demo" className="btn btn-primary btn-lg">
                Send it an order
              </Link>
              <Link to="/console" className="btn btn-lg hero-ghost">
                See the owner desk
              </Link>
            </div>
          </div>
          <div className="hero-demo">
            <HeroDemo />
          </div>
        </section>

        <div className="marquee" aria-label="Messages shops send">
          <div className="marquee-track">
            {[...PHRASES, ...PHRASES].map((p, i) => (
              <span key={i} className="serif" aria-hidden={i >= PHRASES.length}>
                {p}
              </span>
            ))}
          </div>
        </div>

        <Arrivals />
        <Pipeline />
        <Fold />
        <Haggle />

        <section className="rules" aria-labelledby="rules-title">
          <h2 id="rules-title">Four rules the desk never breaks</h2>
          <ol className="rules-list">
            <li>
              <h3>Models never decide numbers.</h3>
              <p>
                A language model proposes which words are products. A plain parser turns “dhai darjan” into 30 pieces, and the price engine sets every
                rupee.
              </p>
              <a href={`${REPO}/blob/main/docs/adr/0001-models-never-decide-numbers.md`}>Read the decision</a>
            </li>
            <li>
              <h3>Unsure means ask.</h3>
              <p>When two packs fit “1 dabba surf”, the shop gets a question with buttons. A wrong guess costs more than a short wait.</p>
              <a href={`${REPO}/blob/main/docs/adr/0007-abstain-instead-of-guess.md`}>Read the decision</a>
            </li>
            <li>
              <h3>No promise without a record.</h3>
              <p>
                Before any reply leaves, a checker traces every ₹ figure and quantity in it to a number you approved. Then a guard model reads it again.
              </p>
              <a href={`${REPO}/blob/main/docs/adr/0004-commitment-checker-before-guard.md`}>Read the decision</a>
            </li>
            <li>
              <h3>Your tap is the last step.</h3>
              <p>The shop confirms the read-back, then you approve. Every step goes into a hash-chained log no one can quietly rewrite.</p>
              <a href={`${REPO}/blob/main/docs/adr/README.md`}>All decisions</a>
            </li>
          </ol>
        </section>

        <section className="closing">
          <p className="closing-word" aria-hidden lang="hi">
            थोक
          </p>
          <div className="closing-copy">
            <h2>Clear the morning’s orders before the first chai goes cold.</h2>
            <div className="hero-ctas">
              <Link to="/console" className="btn btn-primary btn-lg">
                Open the order desk
              </Link>
              <Link to="/demo" className="btn btn-lg hero-ghost">
                Try the live demo
              </Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="foot">
        <Wordmark light />
        <p>
          Built for Infer-a-Thon by Superlinked and Geek Room, Track 1: Agentic businesses in India. Reading runs on SIE models and Sarvam speech.
          Demo data is synthetic.
        </p>
        <nav aria-label="Footer">
          <a href={REPO}>Source on GitHub</a>
          <a href="/api/docs">API docs</a>
          <a href="/privacy">Privacy</a>
        </nav>
      </footer>
    </div>
  )
}
