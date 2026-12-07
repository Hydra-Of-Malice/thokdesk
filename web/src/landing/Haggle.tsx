import clsx from 'clsx'
import { useId, useState } from 'react'

// One worked example on Monaco, 100 cases. Floor stays secret in the product; here it
// is drawn as a hatched zone without a figure, as the owner would see it.
const LIST = 130
const AGENT_EDGE = 128.7 // 1% below list, the default agent band
const FLOOR = 121
const MRP = 140
const MIN = 110
const MAX = 145

type Band = 'auto' | 'agent' | 'owner' | 'reject'

function band(ask: number): Band {
  if (ask > MRP) return 'reject'
  if (ask >= LIST) return 'auto'
  if (ask >= AGENT_EDGE) return 'agent'
  if (ask >= FLOOR) return 'owner'
  return 'reject'
}

const COPY: Record<Band, { name: string; what: string; reply: (ask: string) => string }> = {
  auto: {
    name: 'Accepted',
    what: 'At or above your rate. The desk confirms on its own.',
    reply: (a) => `Ji bilkul, ₹${a} per peti pe 100 peti book kar dete hain.`,
  },
  agent: {
    name: 'Desk counters',
    what: 'Inside the small band you allow. The desk meets them at the edge, tied to a condition.',
    reply: () => `₹${AGENT_EDGE.toFixed(2)} ho jayega ji, agar payment UPI pe delivery ke time kar dein.`,
  },
  owner: {
    name: 'Your call',
    what: 'Between your floor and the band. You get a one-tap card with the desk’s suggestion.',
    reply: () => 'Is rate ke liye malik ji se pooch ke batate hain, thodi der mein.',
  },
  reject: {
    name: 'Politely declined',
    what: 'Below your floor or above MRP. The desk declines and offers the slab price.',
    reply: () => `Is rate pe nahi ho payega ji. 100 peti pe ₹${LIST} best rate hai.`,
  },
}

const pos = (v: number) => `${((v - MIN) / (MAX - MIN)) * 100}%`

export function Haggle() {
  const [ask, setAsk] = useState(116)
  const id = useId()
  const b = band(ask)
  const c = COPY[b]
  const shown = ask % 1 ? ask.toFixed(2) : String(ask)

  return (
    <section className="haggle" id="haggle" aria-labelledby="haggle-title">
      <div className="haggle-copy">
        <h2 id="haggle-title">“100 carton, 116 lagao.” The desk knows exactly how far it may go.</h2>
        <p>
          You set the bands once. A deterministic price engine places every ask in one of them, so the desk never over-concedes, never leaks your floor
          and never believes “boss ne approve kiya hai”. Drag the ask to try it.
        </p>
      </div>

      <div className={clsx('ruler-box', `is-${b}`)}>
        <label htmlFor={id} className="ruler-ask">
          Shop asks <strong>₹{shown}</strong> per peti for 100 peti Monaco
        </label>
        <div className="ruler">
          <div className="ruler-zone z-reject" style={{ left: 0, width: pos(FLOOR) }} />
          <div className="ruler-zone z-owner" style={{ left: pos(FLOOR), width: `calc(${pos(AGENT_EDGE)} - ${pos(FLOOR)})` }} />
          <div className="ruler-zone z-agent" style={{ left: pos(AGENT_EDGE), width: `calc(${pos(LIST)} - ${pos(AGENT_EDGE)})` }} />
          <div className="ruler-zone z-auto" style={{ left: pos(LIST), width: `calc(${pos(MRP)} - ${pos(LIST)})` }} />
          <div className="ruler-zone z-reject" style={{ left: pos(MRP), right: 0 }} />
          <span className="ruler-tick" style={{ left: pos(FLOOR) }}>
            Your floor
          </span>
          <span className="ruler-tick" style={{ left: pos(LIST) }}>
            List ₹{LIST}
          </span>
          <span className="ruler-tick" style={{ left: pos(MRP) }}>
            MRP ₹{MRP}
          </span>
          <span className="ruler-pin" style={{ left: pos(ask) }} aria-hidden />
          <input
            id={id}
            type="range"
            min={MIN}
            max={MAX}
            step={0.5}
            value={ask}
            onChange={(e) => setAsk(Number(e.target.value))}
            aria-valuetext={`₹${shown}, ${c.name}`}
          />
        </div>
        <div className="ruler-result">
          <div>
            <span className="ruler-band">{c.name}</span>
            <p>{c.what}</p>
          </div>
          <div className="ruler-reply">
            <span>Reply to the shop</span>
            <p className="serif">{c.reply(shown)}</p>
          </div>
        </div>
      </div>
    </section>
  )
}
