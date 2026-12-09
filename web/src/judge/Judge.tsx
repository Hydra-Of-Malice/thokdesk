import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { QRCodeSVG } from 'qrcode.react'
import { ArrowRight } from 'lucide-react'
import { formatPhone, useGuestDemo, waLink } from '../landing/guest'
import { useMeta } from '../lib/queries'
import { MarketShell } from '../market/MarketShell'
import { SPECS } from './specs'
import './judge.css'

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

const NO_PHONE = [
  { to: '/demo', label: 'Web demo', note: 'Pick a shop, send a message, watch the desk work.' },
  { to: '/buyer', label: 'Buyer page', note: 'The shops and item numbers the WhatsApp menu uses.' },
  { to: '/seller', label: 'Seller page', note: 'Approve or reject the orders that came in.' },
  { to: '/brief', label: 'Brief', note: 'What the desk does and how it was tested.' },
]

const LOOK_FOR: { text: string; link: ReactNode }[] = [
  {
    text: 'It asks instead of guessing when an item is unclear.',
    link: <Link to="/demo?scenario=unsure">See it in the unsure demo</Link>,
  },
  {
    text: 'Prices come from the price engine, not from a model.',
    link: <Link to="/buyer">See the per-case prices on the buyer page</Link>,
  },
  {
    text: 'The seller approves before anything is booked.',
    link: <Link to="/seller">See the approval cards</Link>,
  },
  {
    text: 'A commitment checker and a guard model check every reply to a shop.',
    link: (
      <a href={`${REPO}/blob/main/docs/adr/0004-commitment-checker-before-guard.md`} target="_blank" rel="noreferrer">
        Read ADR 0004
      </a>
    ),
  },
  {
    text: 'Every message sent is recorded in a hash-chained audit log.',
    link: <Link to="/demo">See the audit entries beside each reply in the web demo</Link>,
  },
]

function Missing({ children }: { children: ReactNode }) {
  return <span className="jd-missing">{children}</span>
}

export default function Judge() {
  const guest = useGuestDemo()
  const meta = useMeta()
  const loading = meta.isLoading
  const code = guest?.seller_code
  const joinText = guest?.join_text

  const missing = (what: string) => (loading ? <Missing>Loading from the API…</Missing> : <Missing>{what}</Missing>)

  const steps: { title: ReactNode; get: ReactNode }[] = [
    {
      title: <>Send {joinText ? <b className="num">{joinText}</b> : missing('The join text is not available: the WhatsApp demo is off.')} to the number.</>,
      get: (
        <>
          “Who are you?” with two buttons, <b>Buyer</b> and <b>Seller</b>.
        </>
      ),
    },
    {
      title: (
        <>
          Tap <b>Buyer</b>, pick shop <b className="num">1</b>, then send <b className="num">1 x 2, 3 x 1</b> (item number x cases).
        </>
      ),
      get: <>The shop’s list first, then a read-back of your order with prices from the rate card and a <b>Haan, sahi hai</b> button.</>,
    },
    {
      title: (
        <>
          Tap <b>Haan, sahi hai</b>.
        </>
      ),
      get: <>The desk checks credit and stock, and the order goes to the seller. Nothing is booked yet.</>,
    },
    {
      title: (
        <>
          Send <b className="num">EXIT</b>, tap <b>Seller</b> and type the demo passcode{' '}
          {code ? <b className="num">{code}</b> : missing('The passcode is not available from the API.')}.
        </>
      ),
      get: <>The orders waiting for you, each as a card with Approve and Reject.</>,
    },
    {
      title: <>Approve the card.</>,
      get: <>The buyer side, on the same phone or another, gets a message that the order is confirmed.</>,
    },
  ]

  return (
    <MarketShell>
      <section className="ld-section jd-intro" aria-labelledby="jd-title">
        <h1 id="jd-title">Judges: try ThokDesk in 90 seconds.</h1>
        <p>
          Order on WhatsApp as a shop, then approve as the seller. The shops, prices and orders are synthetic demo data.
        </p>
        <div className="jd-contact">
          {guest ? (
            <>
              <div>
                <p className="jd-number num">{formatPhone(guest.number!)}</p>
                <p className="jd-sub">
                  The QR code opens WhatsApp with “{guest.join_text}” typed in. Your number is removed after {guest.ttl_hours} hours, or send STOP.
                </p>
                <a href={waLink(guest)} className="btn btn-lg btn-approve" target="_blank" rel="noreferrer">
                  Open WhatsApp
                </a>
              </div>
              <figure className="jd-qr">
                <QRCodeSVG
                  value={waLink(guest)}
                  size={168}
                  level="M"
                  marginSize={2}
                  bgColor="#ffffff"
                  fgColor="#0a0a0a"
                  title={`QR code that opens WhatsApp with “${guest.join_text}” typed in`}
                />
              </figure>
            </>
          ) : (
            <p className="jd-off">
              {loading
                ? 'Loading the WhatsApp number from the API…'
                : 'The WhatsApp demo is off right now, so there is no number or QR code. Use the web paths below.'}
            </p>
          )}
        </div>
      </section>

      <section className="ld-section" aria-labelledby="jd-steps">
        <h2 id="jd-steps" className="jd-h2">
          Five steps, and what you should get back
        </h2>
        <ol className="jd-steps">
          {steps.map((s, i) => (
            <li key={i}>
              <span className="jd-no num">{i + 1}</span>
              <div>
                <p className="jd-do">{s.title}</p>
                <p className="jd-get">
                  <span>You get:</span> {s.get}
                </p>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="ld-section" aria-labelledby="jd-nophone">
        <h2 id="jd-nophone" className="jd-h2">
          No phone?
        </h2>
        <ul className="jd-links">
          {NO_PHONE.map((l) => (
            <li key={l.to}>
              <Link to={l.to} className="ld-link">
                {l.label} <ArrowRight aria-hidden />
              </Link>
              <p>{l.note}</p>
            </li>
          ))}
        </ul>
      </section>

      <section className="ld-section" aria-labelledby="jd-look">
        <h2 id="jd-look" className="jd-h2">
          What to look for
        </h2>
        <ul className="jd-look">
          {LOOK_FOR.map((l) => (
            <li key={l.text}>
              <p>{l.text}</p>
              <span className="jd-look-link ld-link">{l.link}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="ld-section" aria-labelledby="jd-kiro">
        <div className="jd-kiro">
          <h2 id="jd-kiro" className="jd-h2">
            Built with Kiro
          </h2>
          <p className="jd-sub">Each folder in <span className="num">.kiro/specs/</span> holds a requirements, design and tasks file.</p>
          <p className="jd-sub">
            How this was built: <Link to="/kiro">Kiro</Link>, with the specs, steering, hooks and a live MCP tool playground.
          </p>
          <dl>
            {SPECS.map((s) => (
              <div key={s.slug}>
                <dt className="num">{s.slug}</dt>
                <dd>{s.purpose}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>
    </MarketShell>
  )
}
