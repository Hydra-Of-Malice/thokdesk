import clsx from 'clsx'
import { useEffect, useState } from 'react'
import { Check, FileText, Image, Mic, MessageSquareText, Pause, Play } from 'lucide-react'
import { hiLang } from './lang'

type Kind = 'text' | 'voice' | 'photo' | 'pdf'

interface Line {
  product: string
  wrote: string
  qty: string
  amount: string
  conf: number
  ask?: string
}

interface Scenario {
  kind: Kind
  shop: string
  id: string
  lines: Line[]
  total: string
  outcome: 'book' | 'ask'
  question?: string
  options?: string[]
}

const INPUTS: { kind: Kind; label: string; icon: typeof Mic; body: string; devanagari?: boolean }[] = [
  { kind: 'text', label: 'Text, Hinglish', icon: MessageSquareText, body: 'bhaiya 2 peti parle ji 5 wala aur 1 dabba surf bhejo' },
  { kind: 'voice', label: 'Voice note, Hindi', icon: Mic, body: 'दो पेटी पारले जी और ढाई दर्जन लाइफबॉय', devanagari: true },
  { kind: 'photo', label: 'Photo of a chit', icon: Image, body: 'आशीर्वाद आटा 5kg, tata namak 1 peti', devanagari: true },
  { kind: 'pdf', label: 'Purchase order PDF', icon: FileText, body: 'PO-4471: 10 CTN Maggi 70g, 5 CTN Dalda 1L' },
]

const SCENARIOS: Scenario[] = [
  {
    kind: 'text',
    shop: 'Sharma General Store',
    id: 'TD-7K2N',
    lines: [
      { product: 'Parle-G 65 g, ₹5 pack', wrote: '2 peti parle ji 5 wala', qty: '2 cases', amount: '₹1,307.00', conf: 99 },
      { product: 'Surf Excel', wrote: '1 dabba surf', qty: '1 inner', amount: '—', conf: 48, ask: 'Which pack?' },
    ],
    total: '₹1,307.00',
    outcome: 'ask',
    question: 'Surf Excel kaunsa chahiye?',
    options: ['Easy Wash 1 kg', 'Matic 500 g'],
  },
  {
    kind: 'voice',
    shop: 'Gupta Kirana Store',
    id: 'TD-7K3P',
    lines: [
      { product: 'Parle-G 65 g, ₹5 pack', wrote: 'दो पेटी पारले जी', qty: '2 cases', amount: '₹1,307.00', conf: 98 },
      { product: 'Lifebuoy Total 10, 41 g', wrote: 'ढाई दर्जन लाइफबॉय', qty: '30 pieces', amount: '₹259.80', conf: 96 },
    ],
    total: '₹1,566.80',
    outcome: 'book',
  },
  {
    kind: 'photo',
    shop: 'Malhotra Stores',
    id: 'TD-7K4R',
    lines: [
      { product: 'Aashirvaad Atta 5 kg', wrote: 'आशीर्वाद आटा 5kg', qty: '1 bag', amount: '₹268.00', conf: 97 },
      { product: 'Tata Salt 1 kg', wrote: 'tata namak 1 peti', qty: '1 case', amount: '₹625.50', conf: 99 },
    ],
    total: '₹893.50',
    outcome: 'book',
  },
  {
    kind: 'pdf',
    shop: 'Delhi Wholesale Mart',
    id: 'TD-7K5T',
    lines: [
      { product: 'Maggi Masala Noodles 70 g', wrote: '10 CTN Maggi 70g', qty: '10 cases', amount: '₹10,270.00', conf: 100 },
      { product: 'Dalda Vanaspati 1 L', wrote: '5 CTN Dalda 1L', qty: '5 cases', amount: '₹7,182.50', conf: 100 },
    ],
    total: '₹17,452.50',
    outcome: 'book',
  },
]

const STAGES = ['Read', 'Parse numbers', 'Match catalogue', 'Price from rate card', 'Check credit and stock', 'Check the reply']

/**
 * The landing page's signature: one of four shop messages lights up, flows through the
 * desk's stages, and lands as a priced order that either waits for the owner's tap or goes
 * back to the shop as a question. Synthetic demo data.
 */
export function HeroDiagram() {
  const reduce = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const [index, setIndex] = useState(0)
  const [phase, setPhase] = useState(reduce ? 9 : 0)
  const [paused, setPaused] = useState(false)
  const s = SCENARIOS[index]
  const still = reduce || paused

  useEffect(() => {
    if (still) return
    // 0 idle, 1 wire in, 2..7 stages, 8 lines, 9 total, 10 pressed, 11 booked
    const at = [0, 350, 900, 1080, 1260, 1440, 1620, 1800, 2150, 2900, 3700, 4050]
    const timers = at.map((t, i) => window.setTimeout(() => setPhase(i), t))
    timers.push(window.setTimeout(() => setIndex((x) => (x + 1) % SCENARIOS.length), 6800))
    return () => timers.forEach(window.clearTimeout)
  }, [index, still])

  const stagesDone = Math.max(0, Math.min(STAGES.length, phase - 1))
  const booked = s.outcome === 'book' && phase >= 11
  const pressing = s.outcome === 'book' && phase === 10

  const pick = (i: number) => {
    setIndex(i)
    // Held still: show the chosen message's finished draft at once, waiting for the owner.
    if (still) setPhase(9)
  }

  return (
    <>
      <div className="dg" role="group" aria-label="How a shop message becomes an order. Synthetic example.">
        <ol className="dg-inputs">
          {INPUTS.map((input, i) => {
            const Icon = input.icon
            const on = i === index
            return (
              <li key={input.kind}>
                <button className={clsx('dg-input', on && 'is-on')} onClick={() => pick(i)} aria-pressed={on}>
                  <span className="dg-input-head">
                    <Icon aria-hidden />
                    {input.label}
                  </span>
                  {input.kind === 'voice' && (
                    <span className="dg-wave" aria-hidden>
                      {Array.from({ length: 30 }, (_, k) => (
                        <i key={k} style={{ height: `${25 + Math.abs(Math.sin(k * 1.9) * Math.cos(k * 0.7)) * 75}%` }} />
                      ))}
                    </span>
                  )}
                  <span className={clsx('dg-input-body', input.devanagari && 'is-deva')} lang={hiLang(input.body)}>
                    {input.body}
                  </span>
                </button>
              </li>
            )
          })}
        </ol>

        <svg className="dg-wires" viewBox="0 0 80 400" preserveAspectRatio="none" aria-hidden>
          {[50, 150, 250, 350].map((y, i) => (
            <g key={y}>
              <path d={`M0 ${y} C 40 ${y}, 40 200, 80 200`} className="dg-wire" />
              <path
                d={`M0 ${y} C 40 ${y}, 40 200, 80 200`}
                className={clsx('dg-wire-live', i === index && phase >= 1 && 'is-on')}
                pathLength={1}
              />
            </g>
          ))}
        </svg>

        <div className={clsx('dg-core', phase >= 1 && 'is-on')}>
          <div className="dg-core-head">
            <span className="dg-core-mark" aria-hidden>
              थो
            </span>
            <span>ThokDesk</span>
          </div>
          <ol className="dg-stages">
            {STAGES.map((st, i) => (
              <li key={st} className={clsx(i < stagesDone && 'is-done', i === stagesDone && phase >= 2 && phase < 8 && 'is-now')}>
                <span className="dg-tick" aria-hidden>
                  {i < stagesDone ? <Check /> : null}
                </span>
                {st}
              </li>
            ))}
          </ol>
          <p className="dg-core-note">Models read words. Rules set every number.</p>
        </div>

        <svg className="dg-wire-out" viewBox="0 0 60 400" preserveAspectRatio="none" aria-hidden>
          <path d="M0 200 H60" className="dg-wire" />
          <path d="M0 200 H60" className={clsx('dg-wire-live', phase >= 8 && 'is-on')} pathLength={1} />
        </svg>

        <div className="dg-order">
          <header className="dg-order-head">
            <div>
              <strong>{s.shop}</strong>
              <span>Order draft</span>
            </div>
            <code>{s.id}</code>
          </header>
          <ol className="dg-lines">
            {s.lines.map((l, i) => (
              <li key={l.product + index} className={clsx(phase >= 8 && 'is-in', l.ask && 'is-ask')} style={{ transitionDelay: `${i * 160}ms` }}>
                <div className="dg-line-main">
                  <span className="dg-prod">{l.product}</span>
                  <span className="dg-wrote">
                    Shop wrote: <span lang={hiLang(l.wrote)}>{l.wrote}</span>
                  </span>
                </div>
                <span className="dg-qty">{l.qty}</span>
                <span className="dg-amt">{l.amount}</span>
                <span className={clsx('dg-conf', l.conf >= 90 ? 'hi' : 'lo')}>
                  <i>
                    <s style={{ width: `${l.conf}%` }} />
                  </i>
                  <b>{l.conf}%</b>
                </span>
                {l.ask && <span className="dg-ask">{l.ask}</span>}
              </li>
            ))}
          </ol>
          <footer className="dg-foot">
            <div className="dg-total">
              <span>Subtotal</span>
              <strong className={clsx(phase < 9 && 'is-pending')}>{phase >= 9 ? s.total : '₹ —'}</strong>
            </div>
            {s.outcome === 'book' ? (
              <div className={clsx('dg-approve', pressing && 'is-pressing', booked && 'is-booked')}>
                <span className="dg-approve-idle">Approve order</span>
                <span className="dg-approve-done">
                  <Check aria-hidden /> Booked, shop notified
                </span>
              </div>
            ) : phase < 9 ? (
              <span className="dg-waiting">Reading the order…</span>
            ) : (
              <div className="dg-asked">
                <span className="dg-asked-q">{s.question}</span>
                <span className="dg-asked-opts">
                  {s.options?.map((o) => (
                    <em key={o}>{o}</em>
                  ))}
                </span>
              </div>
            )}
          </footer>
        </div>
      </div>
      <div className="hero-note">
        <p>Synthetic example from the demo distributor. Click a message to replay it.</p>
        {!reduce && (
          <button type="button" className="hero-pause" onClick={() => setPaused((p) => !p)}>
            {paused ? <Play aria-hidden /> : <Pause aria-hidden />}
            {paused ? 'Play the loop' : 'Pause the loop'}
          </button>
        )}
      </div>
    </>
  )
}
