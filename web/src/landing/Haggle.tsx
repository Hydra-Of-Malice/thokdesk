import clsx from 'clsx'
import { useId, useState } from 'react'

// One worked example on Monaco, 100 cases, with synthetic rates. Floor stays secret in the
// product; here it is drawn as a hatched zone without a figure, as the owner would see it.
// Replies follow the backend's Hinglish templates (replies/render.py render_negotiation): the
// shop's own ask is never echoed, and an agreed rate still waits for the owner's approval.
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

const APPROVAL = 'Order malik ji ki manzoori ke baad hi aage badhega.'

const COPY: Record<Band, { name: string; what: string; reply: (ask: number) => string }> = {
  auto: {
    name: 'Rate agreed',
    what: 'At or above your rate. The desk agrees your list rate on its own; the order still waits for your approval.',
    reply: () => `Ji bhaiya, 100 peti Monaco ₹${LIST} per peti pe chalega. ${APPROVAL}`,
  },
  agent: {
    name: 'Desk counters',
    what: 'Inside the small band you allow. The desk meets them at the edge, tied to a condition.',
    reply: () =>
      `Bhaiya, 100 peti Monaco pe hamara rate ₹${LIST} per peti hai. Delivery pe UPI se payment karenge to ₹${AGENT_EDGE.toFixed(2)} kar denge. ${APPROVAL}`,
  },
  owner: {
    name: 'Your call',
    what: 'Between your floor and the band. You get a one-tap card with the desk’s suggestion.',
    reply: () => 'Yeh rate mere haath mein nahi hai, main sahab se pooch ke batata hoon.',
  },
  reject: {
    name: 'Politely declined',
    what: 'Below your floor or above MRP. The desk declines and offers the slab price.',
    reply: (a) =>
      a > MRP
        ? `Bhaiya, is quantity pe hamara rate ₹${LIST} per peti hai.`
        : `Bhaiya, 100 peti Monaco pe itna kam rate nahi ho payega. Is quantity pe hamara rate ₹${LIST} per peti hai.`,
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
    <section className="ld-section haggle" id="haggle" aria-labelledby="haggle-title">
      <div className="ld-head">
        <h2 id="haggle-title">“100 carton, 116 lagao.” The desk knows exactly how far it may go.</h2>
        <p>
          You set the bands once. A deterministic price engine places every ask in one of them, so the desk never over-concedes, never reveals your
          floor and never believes “boss ne approve kiya hai”. Drag the ask.
        </p>
      </div>

      <div className={clsx('hg', `is-${b}`)}>
        <div className="hg-top">
          <label htmlFor={id} className="hg-ask">
            Shop asks <strong className="num">₹{shown}</strong> per case for 100 cases of Monaco
          </label>
          <span className="hg-band">{c.name}</span>
        </div>
        <p className="hg-note">Synthetic rates, for illustration.</p>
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
        <div className="hg-result">
          <p>{c.what}</p>
          <div className="hg-reply">
            <span>Reply to the shop</span>
            <p>{c.reply(ask)}</p>
          </div>
        </div>
      </div>
    </section>
  )
}
