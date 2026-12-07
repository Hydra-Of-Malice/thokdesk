import clsx from 'clsx'
import { useEffect, useState } from 'react'
import { FileText, Mic, MessageSquareText } from 'lucide-react'
import { Stamp } from '../components/ui'

interface Line {
  heard: string
  product: string
  qty: string
  amount: string
  conf: number
  ask?: string
}

interface Example {
  shop: string
  kind: 'text' | 'voice' | 'pdf'
  kindLabel: string
  message: string
  serif: boolean
  lines: Line[]
  total: string
  outcome: 'approved' | 'ask'
  question?: string
  options?: string[]
}

const EXAMPLES: Example[] = [
  {
    shop: 'Sharma General Store',
    kind: 'text',
    kindLabel: 'Text in Hinglish',
    message: 'bhaiya 2 peti parle ji 5 wala aur 1 dabba surf bhejo',
    serif: true,
    lines: [
      { heard: '2 peti parle ji 5 wala', product: 'Parle-G 65 g, ₹5 pack', qty: '2 peti', amount: '₹1,307', conf: 99 },
      { heard: '1 dabba surf', product: 'Surf Excel, which pack?', qty: '1 dabba', amount: '—', conf: 48, ask: 'Two packs fit' },
    ],
    total: '₹1,307',
    outcome: 'ask',
    question: 'Surf Excel kaunsa chahiye?',
    options: ['Easy Wash 1 kg', 'Matic 500 g'],
  },
  {
    shop: 'Gupta Kirana Store',
    kind: 'voice',
    kindLabel: 'Voice note in Hindi',
    message: 'दो पेटी पारले जी और ढाई दर्जन लाइफबॉय भेज देना',
    serif: true,
    lines: [
      { heard: 'दो पेटी पारले जी', product: 'Parle-G 65 g, ₹5 pack', qty: '2 peti', amount: '₹1,307', conf: 98 },
      { heard: 'ढाई दर्जन लाइफबॉय', product: 'Lifebuoy Total 10, 41 g', qty: '30 pcs', amount: '₹271.50', conf: 96 },
    ],
    total: '₹1,578.50',
    outcome: 'approved',
  },
  {
    shop: 'Delhi Wholesale Mart',
    kind: 'pdf',
    kindLabel: 'Purchase order PDF',
    message: 'PO-4471\n10 CTN Maggi Masala 70g\n5 CTN Dalda Vanaspati 1L',
    serif: false,
    lines: [
      { heard: '10 CTN Maggi Masala 70g', product: 'Maggi Masala Noodles 70 g', qty: '10 peti', amount: '₹10,270', conf: 100 },
      { heard: '5 CTN Dalda Vanaspati 1L', product: 'Dalda Vanaspati 1 L', qty: '5 peti', amount: '₹7,182.50', conf: 100 },
    ],
    total: '₹17,452.50',
    outcome: 'approved',
  },
]

const ICON = { text: MessageSquareText, voice: Mic, pdf: FileText }

/**
 * The hero's one orchestrated moment: a shop's message turns into a priced bill slip,
 * then either the owner's stamp lands or the desk asks the shop instead of guessing.
 */
export function HeroDemo() {
  const reduce = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const [index, setIndex] = useState(0)
  const [typed, setTyped] = useState(reduce ? Infinity : 0)
  const [phase, setPhase] = useState(reduce ? 4 : 0)
  const ex = EXAMPLES[index]

  useEffect(() => {
    if (reduce) return
    const timers: number[] = []
    setTyped(0)
    setPhase(0)
    const chars = [...ex.message].length
    const speed = ex.kind === 'pdf' ? 14 : 32
    let i = 0
    const tick = window.setInterval(() => {
      i += 1
      setTyped(i)
      if (i >= chars) window.clearInterval(tick)
    }, speed)
    const typedAt = chars * speed + 350
    timers.push(window.setTimeout(() => setPhase(1), typedAt))
    timers.push(window.setTimeout(() => setPhase(2), typedAt + 600))
    timers.push(window.setTimeout(() => setPhase(3), typedAt + 600 + ex.lines.length * 380 + 300))
    timers.push(window.setTimeout(() => setPhase(4), typedAt + 600 + ex.lines.length * 380 + 1100))
    timers.push(window.setTimeout(() => setIndex((x) => (x + 1) % EXAMPLES.length), typedAt + 6200))
    return () => {
      window.clearInterval(tick)
      timers.forEach(window.clearTimeout)
    }
  }, [index, ex, reduce])

  const Icon = ICON[ex.kind]
  const shown = [...ex.message].slice(0, typed).join('')

  return (
    <div className="hd" aria-label="Example: a shop message becomes a priced order">
      <div className="hd-tabs" role="tablist" aria-label="Examples">
        {EXAMPLES.map((e, i) => {
          const I = ICON[e.kind]
          return (
            <button key={e.shop} role="tab" aria-selected={i === index} className={clsx(i === index && 'is-on')} onClick={() => setIndex(i)}>
              <I aria-hidden />
              {e.kindLabel}
            </button>
          )
        })}
      </div>

      <div className="hd-chat">
        <div className={clsx('hd-bubble', ex.kind === 'pdf' && 'is-doc')}>
          <span className="hd-from">
            <Icon aria-hidden /> {ex.shop}
          </span>
          {ex.kind === 'voice' && (
            <span className="hd-wave" aria-hidden>
              {Array.from({ length: 34 }, (_, i) => (
                <i key={i} style={{ height: `${20 + Math.abs(Math.sin(i * 1.7)) * 70}%` }} />
              ))}
            </span>
          )}
          <p className={clsx(ex.serif && 'serif')}>
            {shown}
            {typed < [...ex.message].length && <span className="hd-caret" aria-hidden />}
          </p>
        </div>
      </div>

      <div className={clsx('hd-slip', phase >= 1 && 'is-in')}>
        <div className="hd-perf" aria-hidden />
        <div className="hd-slip-top">
          <strong>{ex.shop}</strong>
          <span className="serif">No. TD-{(7341 + index * 17).toString(36).toUpperCase()}</span>
        </div>
        <ol>
          {ex.lines.map((l, i) => (
            <li key={l.heard} className={clsx(phase >= 2 && 'is-in', l.ask && 'is-ask')} style={{ transitionDelay: `${i * 380}ms` }}>
              <span className={clsx('hd-heard', ex.serif && 'serif')}>{l.heard}</span>
              <span className="hd-prod">{l.product}</span>
              <span className="hd-qty">{l.qty}</span>
              <span className="hd-amt">{l.amount}</span>
              <span className={clsx('hd-conf', l.conf >= 90 ? 'hi' : 'lo')}>{l.conf}%</span>
            </li>
          ))}
        </ol>
        <div className={clsx('hd-total', phase >= 3 && 'is-in')}>
          <span>{ex.outcome === 'ask' ? 'Waiting for the shop' : 'Shop confirmed. Your tap:'}</span>
          <strong>{ex.total}</strong>
        </div>
        {ex.outcome === 'approved' && phase >= 4 && (
          <div className="hd-stamp">
            <Stamp kind="approved" play={!reduce} />
          </div>
        )}
      </div>

      {ex.outcome === 'ask' && (
        <div className={clsx('hd-reply', phase >= 4 && 'is-in')}>
          <p className="serif">{ex.question}</p>
          <div>
            {ex.options?.map((o) => (
              <span key={o}>{o}</span>
            ))}
          </div>
          <small>The desk asks instead of guessing.</small>
        </div>
      )}
    </div>
  )
}
