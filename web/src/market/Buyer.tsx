import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check, Copy, Minus, Plus } from 'lucide-react'
import { Empty, ErrorNote, Loading } from '../components/ui'
import { SignIn } from '../console/SignIn'
import { formatPhone, useGuestDemo, waLink } from '../landing/guest'
import { rupees } from '../lib/format'
import { useStorefronts } from '../lib/queries'
import type { Storefront } from '../lib/types'
import { needsSignIn } from './auth'
import { MarketShell } from './MarketShell'
import { Workflow } from './Workflow'

type Cart = Record<number, number> // item number -> cases

/** The order line a buyer sends on WhatsApp, in the menu's item-number form: "1 x 2, 3 x 1". */
function orderLine(cart: Cart): string {
  return Object.entries(cart)
    .filter(([, qty]) => qty > 0)
    .sort(([a], [b]) => Number(a) - Number(b))
    .map(([no, qty]) => `${no} x ${qty}`)
    .join(', ')
}

export default function Buyer() {
  const fronts = useStorefronts()
  const [pick, setPick] = useState(1)
  const [carts, setCarts] = useState<Record<number, Cart>>({})

  if (needsSignIn(fronts.error)) return <SignIn onDone={() => fronts.refetch()} />

  const list = fronts.data?.storefronts ?? []
  const front = list.find((f) => f.number === pick) ?? list[0]
  const cart = (front && carts[front.number]) || {}
  const setQty = (no: number, qty: number) =>
    front && setCarts((all) => ({ ...all, [front.number]: { ...all[front.number], [no]: Math.max(0, Math.min(99, qty)) } }))

  return (
    <MarketShell>
      <section className="ld-section mk-intro" aria-labelledby="buyer-title">
        <p className="mk-kicker">Buyer</p>
        <h1 id="buyer-title">Pick a shop, fill a list, send it on WhatsApp.</h1>
        <p>
          You are a kirana shop buying from a distributor. Every price below comes from the desk’s price engine for a new demo shop, per case. The
          item numbers are the ones the WhatsApp menu uses, so the list you build here can be sent as it is.
        </p>
        <Workflow role="buyer" />
      </section>

      <section className="ld-section mk-buyer" aria-label="Shops and items">
        {fronts.isLoading && <Loading label="Loading the shops" />}
        {fronts.error && !needsSignIn(fronts.error) && <ErrorNote error={fronts.error} retry={() => fronts.refetch()} />}
        {fronts.data && !list.length && <Empty title="No shops yet">The demo catalogue has no storefronts.</Empty>}
        {front && (
          <>
            <div className="mk-fronts" role="tablist" aria-label="Shops">
              {list.map((f) => {
                const count = Object.values(carts[f.number] ?? {}).filter((q) => q > 0).length
                return (
                  <button
                    key={f.key}
                    type="button"
                    role="tab"
                    aria-selected={f.number === front.number}
                    className="mk-front"
                    onClick={() => setPick(f.number)}
                  >
                    <span className="mk-front-no num">{f.number}</span>
                    <span className="mk-front-name">{f.name}</span>
                    <span className="mk-front-blurb">{f.blurb}</span>
                    {count > 0 && <span className="mk-front-count num">{count} in list</span>}
                  </button>
                )
              })}
            </div>
            <div className="mk-shop">
              <ItemTable front={front} cart={cart} setQty={setQty} />
              <OrderPanel front={front} cart={cart} clear={() => setCarts((all) => ({ ...all, [front.number]: {} }))} />
            </div>
          </>
        )}
      </section>
    </MarketShell>
  )
}

function ItemTable({ front, cart, setQty }: { front: Storefront; cart: Cart; setQty: (no: number, qty: number) => void }) {
  return (
    <div className="mk-table-wrap">
      <table className="mk-table">
        <caption>
          {front.name} <span>reply {front.number} on WhatsApp to open it</span>
        </caption>
        <thead>
          <tr>
            <th scope="col">No.</th>
            <th scope="col">Item</th>
            <th scope="col" className="mk-r">
              Per case
            </th>
            <th scope="col" className="mk-r">
              Cases
            </th>
          </tr>
        </thead>
        <tbody>
          {front.items.map((item) => {
            const qty = cart[item.number] ?? 0
            return (
              <tr key={item.sku_id} className={qty > 0 ? 'is-picked' : undefined}>
                <td className="num mk-no">{item.number}</td>
                <th scope="row">
                  {item.name}
                  <span className="mk-sub">case of {item.pieces_per_case}</span>
                </th>
                <td className="num mk-r">{item.case_price.display}</td>
                <td className="mk-r">
                  <div className="mk-step" role="group" aria-label={`Cases of ${item.name}`}>
                    <button type="button" aria-label="One case fewer" disabled={qty === 0} onClick={() => setQty(item.number, qty - 1)}>
                      <Minus aria-hidden />
                    </button>
                    <output className="num" aria-live="polite">
                      {qty}
                    </output>
                    <button type="button" aria-label="One case more" onClick={() => setQty(item.number, qty + 1)}>
                      <Plus aria-hidden />
                    </button>
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function OrderPanel({ front, cart, clear }: { front: Storefront; cart: Cart; clear: () => void }) {
  const guest = useGuestDemo()
  const [copied, setCopied] = useState(false)
  const line = orderLine(cart)
  const picked = useMemo(() => front.items.filter((i) => (cart[i.number] ?? 0) > 0), [front, cart])
  const estimate = picked.reduce((sum, i) => sum + (i.case_price.paise ?? 0) * (cart[i.number] ?? 0), 0)

  async function copy() {
    try {
      await navigator.clipboard.writeText(line)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      setCopied(false)
    }
  }

  return (
    <aside className="mk-panel" aria-labelledby="mk-panel-title">
      <h2 id="mk-panel-title">Your list</h2>
      {picked.length === 0 ? (
        <p className="mk-muted">Add cases with the + buttons. Your list stays here while you look at other shops.</p>
      ) : (
        <>
          <ul className="mk-lines">
            {picked.map((i) => (
              <li key={i.sku_id}>
                <span>
                  <span className="num">{cart[i.number]}</span> × {i.name}
                </span>
                <span className="num">{rupees((i.case_price.paise ?? 0) * (cart[i.number] ?? 0))}</span>
              </li>
            ))}
          </ul>
          <p className="mk-total">
            <span>List-price estimate</span>
            <strong className="num">{rupees(estimate)}</strong>
          </p>
          <p className="mk-muted">The desk reads the order back with the final prices and slab discounts. Nothing is booked until you tap Yes.</p>
          <div className="mk-line">
            <code>{line}</code>
            <button type="button" className="btn btn-sm btn-quiet" onClick={copy}>
              {copied ? <Check aria-hidden /> : <Copy aria-hidden />} {copied ? 'Copied' : 'Copy'}
            </button>
          </div>
          <button type="button" className="btn btn-sm btn-ghost" onClick={clear}>
            Clear this list
          </button>
        </>
      )}

      <h3>Send it on WhatsApp</h3>
      {guest ? (
        <>
          <ol className="mk-steps">
            <li>
              Send <b className="num">{guest.join_text}</b> to <span className="num">{formatPhone(guest.number!)}</span>.
            </li>
            <li>
              Tap <b>Buyer</b>, then reply <b className="num">{front.number}</b> for {front.name}.
            </li>
            <li>{line ? <>Paste your list and tap Yes on the read-back.</> : <>Send item numbers and cases, for example “1 x 2”.</>}</li>
          </ol>
          <a href={waLink(guest)} className="btn btn-md btn-approve" target="_blank" rel="noreferrer">
            Open WhatsApp
          </a>
        </>
      ) : (
        <p className="mk-muted">
          WhatsApp is not connected on this server. Watch the same flow in the{' '}
          <Link to="/demo" className="ld-link">
            live demo
          </Link>
          .
        </p>
      )}
      <p className="mk-muted">
        Your order then waits for the seller. Play the seller on the{' '}
        <Link to="/seller" className="ld-link">
          seller page
        </Link>
        .
      </p>
    </aside>
  )
}
