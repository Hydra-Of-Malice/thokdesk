import { useMemo, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { KeyRound, LogOut } from 'lucide-react'
import { OrderSlip } from '../components/OrderSlip'
import { Empty, ErrorNote, Loading, StatusTag, Tabs } from '../components/ui'
import { SignIn } from '../console/SignIn'
import { formatPhone, useGuestDemo, waLink } from '../landing/guest'
import { rupees, when } from '../lib/format'
import { useSellerDesk, useStorefronts } from '../lib/queries'
import { needsSignIn } from './auth'
import { MarketShell } from './MarketShell'
import { Workflow } from './Workflow'

const SELLER_KEY = 'thokdesk.demo-seller'
const ALL = 'all'
const OTHER = 'other'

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
  const desk = useSellerDesk()
  const guest = useGuestDemo()
  const [shop, setShop] = useState<string>(ALL)

  const waiting = useMemo(() => desk.data?.waiting ?? [], [desk.data])
  const shown = useMemo(
    () => waiting.filter((o) => shop === ALL || (shop === OTHER ? !o.storefront : o.storefront === shop)),
    [waiting, shop],
  )

  if (needsSignIn(desk.error)) return <SignIn onDone={() => desk.refetch()} />
  if (desk.isLoading) return <Loading label="Loading the orders" />
  if (desk.error) return <ErrorNote error={desk.error} retry={() => desk.refetch()} />
  if (!desk.data) return null

  const fronts = desk.data.storefronts
  const count = (name: string) => waiting.filter((o) => (name === OTHER ? !o.storefront : o.storefront === name)).length
  const others = count(OTHER)
  const total = shown.reduce((s, o) => s + (o.subtotal.paise ?? 0), 0)

  return (
    <div className="mk-desk">
      <div className="mk-desk-head">
        <div>
          <h2>
            {waiting.length ? `${waiting.length} ${waiting.length === 1 ? 'order waits' : 'orders wait'} for you` : 'No order is waiting'}
          </h2>
          <p className="mk-muted">
            {shown.length ? `${rupees(total)} across the orders shown. ` : ''}The list refreshes every few seconds.
          </p>
        </div>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onLeave}>
          <LogOut aria-hidden /> Leave the seller role
        </button>
      </div>

      <Tabs<string>
        value={shop}
        onChange={setShop}
        options={[
          { value: ALL, label: `All shops ${waiting.length}` },
          ...fronts.map((name) => ({ value: name, label: `${name} ${count(name)}` })),
          ...(others ? [{ value: OTHER, label: `Shop not recorded ${others}` }] : []),
        ]}
      />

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
              <p className="mk-order-front">{o.storefront ? `Placed at ${o.storefront}` : 'Storefront not recorded'}</p>
              <OrderSlip summary={o} onDecided={() => setTimeout(() => desk.refetch(), 1600)} />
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
