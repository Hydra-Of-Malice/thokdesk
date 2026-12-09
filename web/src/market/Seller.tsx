import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { KeyRound, LogOut } from 'lucide-react'
import { OrderSlip } from '../components/OrderSlip'
import { Empty, ErrorNote, Loading, StatusTag } from '../components/ui'
import { SignIn } from '../console/SignIn'
import { formatPhone, useGuestDemo, waLink } from '../landing/guest'
import { rupees, when } from '../lib/format'
import { useSellerDesk, useStorefronts } from '../lib/queries'
import { needsSignIn } from './auth'
import { MarketShell } from './MarketShell'
import { Workflow } from './Workflow'

const SELLER_KEY = 'thokdesk.demo-seller'
const SHOP_KEY = 'thokdesk.sellerShop'

function readShop(): string | null {
  try {
    return localStorage.getItem(SHOP_KEY) || null
  } catch {
    return null
  }
}

function writeShop(key: string | null) {
  try {
    if (key) localStorage.setItem(SHOP_KEY, key)
    else localStorage.removeItem(SHOP_KEY)
  } catch {
    /* private mode: the choice lasts for this visit */
  }
}

function readSeller(): boolean {
  try {
    return sessionStorage.getItem(SELLER_KEY) === '1'
  } catch {
    return false
  }
}

function writeSeller(on: boolean) {
  try {
    if (on) sessionStorage.setItem(SELLER_KEY, '1')
    else sessionStorage.removeItem(SELLER_KEY)
  } catch {
    /* private mode: the gate just asks again next visit */
  }
}

export default function Seller() {
  const [seller, setSeller] = useState(readSeller)
  return (
    <MarketShell>
      <section className="ld-section mk-intro" aria-labelledby="seller-title">
        <p className="mk-kicker">Seller</p>
        <h1 id="seller-title">Decide the orders the buyers sent.</h1>
        <p>
          You are the distributor. Demo orders that buyers confirmed on WhatsApp wait here, grouped by the shop they were placed at. Approve or
          reject one and the buyer hears back on WhatsApp within seconds. Orders from the distributor’s registered shops never show here.
        </p>
        <Workflow role="seller" />
      </section>
      <section className="ld-section mk-seller" aria-label="Seller desk">
        {seller ? (
          <SellerDesk
            onLeave={() => {
              writeSeller(false)
              setSeller(false)
            }}
          />
        ) : (
          <CodeGate
            onPass={() => {
              writeSeller(true)
              setSeller(true)
            }}
          />
        )}
      </section>
    </MarketShell>
  )
}

/** The demo seller code, shown on the page: it marks the switch to the seller role, it guards nothing. */
function CodeGate({ onPass }: { onPass: () => void }) {
  const fronts = useStorefronts()
  const [value, setValue] = useState('')
  const [wrong, setWrong] = useState(false)
  if (needsSignIn(fronts.error)) return <SignIn onDone={() => fronts.refetch()} />
  const code = fronts.data?.seller_code ?? ''

  function submit(e: FormEvent) {
    e.preventDefault()
    if (code && value.replace(/\s+/g, '') === code) onPass()
    else setWrong(true)
  }

  return (
    <form className="mk-gate" onSubmit={submit} aria-labelledby="gate-title">
      <KeyRound aria-hidden className="mk-gate-icon" />
      <h2 id="gate-title">Enter the demo seller code</h2>
      <p>
        The same code works on WhatsApp: say hi, tap Seller and type it. It is printed here because this is a demo, not a real sign-in.
      </p>
      {fronts.isLoading ? (
        <Loading label="Loading the code" />
      ) : (
        <p className="mk-gate-code">
          Demo seller code <b className="num">{code}</b>
        </p>
      )}
      <label className="mk-gate-field">
        <span>Seller code</span>
        <input
          inputMode="numeric"
          autoComplete="off"
          value={value}
          onChange={(e) => {
            setValue(e.target.value)
            setWrong(false)
          }}
          aria-invalid={wrong}
          aria-describedby={wrong ? 'gate-wrong' : undefined}
        />
      </label>
      {wrong && (
        <p id="gate-wrong" className="mk-gate-wrong" role="alert">
          That code is not right. Type {code}.
        </p>
      )}
      <button type="submit" className="btn btn-md btn-primary" disabled={!code}>
        Open the seller desk
      </button>
    </form>
  )
}

function SellerDesk({ onLeave }: { onLeave: () => void }) {
  const [shop, setShopState] = useState<string | null>(readShop)
  const fronts = useStorefronts()
  // A remembered key the desk no longer lists means all shops.
  const key = shop && fronts.data?.storefronts.some((f) => f.key === shop) ? shop : fronts.data ? null : shop
  const desk = useSellerDesk(key)
  const guest = useGuestDemo()

  function pick(next: string | null) {
    setShopState(next)
    writeShop(next)
  }

  const shown = desk.data?.waiting ?? []

  if (needsSignIn(desk.error)) return <SignIn onDone={() => desk.refetch()} />
  if (desk.isLoading) return <Loading label="Loading the orders" />
  if (desk.error) return <ErrorNote error={desk.error} retry={() => desk.refetch()} />
  if (!desk.data) return null

  const chosen = fronts.data?.storefronts.find((f) => f.key === key)
  const total = shown.reduce((s, o) => s + (o.subtotal.paise ?? 0), 0)

  return (
    <div className="mk-desk">
      <div className="mk-desk-head">
        <div>
          <h2>
            {shown.length ? `${shown.length} ${shown.length === 1 ? 'order waits' : 'orders wait'} for you` : 'No order is waiting'}
            {chosen ? ` at ${chosen.name}` : ''}
          </h2>
          <p className="mk-muted">
            {shown.length ? `${rupees(total)} across the orders shown. ` : ''}The list refreshes every few seconds.
          </p>
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onLeave}>
          <LogOut aria-hidden /> Leave the seller role
        </button>
      </div>

      <div className="mk-chips" role="group" aria-label="Shop to look at">
        <button type="button" className="mk-chip" aria-pressed={!key} onClick={() => pick(null)}>
          All shops
        </button>
        {(fronts.data?.storefronts ?? []).map((f) => (
          <button key={f.key} type="button" className="mk-chip" aria-pressed={key === f.key} onClick={() => pick(f.key)}>
            {f.name}
          </button>
        ))}
      </div>

      {shown.length === 0 ? (
        <Empty
          title="Nothing to decide"
          action={
            <Link to="/buyer" className="btn btn-md btn-primary">
              Place an order as a buyer
            </Link>
          }
        >
          When a buyer taps Yes on the read-back, the order appears here.
          {guest && (
            <>
              {' '}
              Send <b className="num">{guest.join_text}</b> to{' '}
              <a href={waLink(guest)} className="ld-link" target="_blank" rel="noreferrer">
                <span className="num">{formatPhone(guest.number!)}</span>
              </a>{' '}
              to try it.
            </>
          )}
        </Empty>
      ) : (
        <div className="mk-orders">
          {shown.map((o) => (
            <div key={o.order_id} className="mk-order">
              <p className="mk-order-front">{o.storefront
                  ? `Placed at ${o.storefront}`
                  : o.storefronts?.length
                    ? `Items from ${o.storefronts.join(' and ')}`
                    : 'Storefront not recorded'}</p>
              <OrderSlip summary={o} plain onDecided={() => setTimeout(() => desk.refetch(), 1600)} />
            </div>
          ))}
        </div>
      )}

      {desk.data.decided.length > 0 && (
        <div className="mk-decided">
          <h3>Decided lately</h3>
          <ul>
            {desk.data.decided.map((o) => (
              <li key={o.order_id}>
                <span className="num">{o.order_id}</span>
                <span>
                  {o.shop_name}
                  {o.storefront ? ` from ${o.storefront}` : ''}
                </span>
                <span className="num">{o.subtotal.display}</span>
                <StatusTag status={o.status} />
                <span className="mk-muted">{when(o.updated_at)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
