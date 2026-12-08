import { useDeferredValue, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Ban, Trash2 } from 'lucide-react'
import { ApiError, api, qs } from '../../lib/api'
import type { CustomerDetail, Ledger, Paged, Sku } from '../../lib/types'
import { LANGUAGE_LABEL, day, n, rupees, when } from '../../lib/format'
import { useCustomer } from '../../lib/queries'
import {
  Button,
  Empty,
  ErrorNote,
  Field,
  Loading,
  Meter,
  PageHeader,
  Panel,
  StatusTag,
  Tag,
  useToast,
} from '../../components/ui'
import './shops.css'

const TIER_LABEL: Record<string, string> = {
  retailer: 'Retailer',
  wholesaler: 'Wholesaler',
  modern_trade: 'Modern trade',
}

type Alias = { phrase: string; sku_id: string; name: string | null }
type Recommendation = { sku_id: string; name: string; similar_shops: number; reason: string }

function toPaise(text: string): number | null {
  const clean = text.replace(/[₹,\s]/g, '')
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null
  return Math.round(Number(clean) * 100)
}

function phone(wa: string): string {
  if (/^91\d{10}$/.test(wa)) return `+91 ${wa.slice(2, 7)} ${wa.slice(7)}`
  return `+${wa}`
}

function problem(err: unknown, what: string): string {
  const msg = err instanceof Error ? err.message : 'the server did not answer'
  return `${what}: ${msg}.`
}

export default function ShopDetail() {
  const { id } = useParams()
  const shop = useCustomer(id)

  return (
    <>
      <Link to="/console/shops" className="back">
        <ArrowLeft aria-hidden />
        Shops
      </Link>
      {shop.isPending ? (
        <Loading label="Loading shop" />
      ) : shop.isError ? (
        shop.error instanceof ApiError && shop.error.status === 404 ? (
          <Empty title="No shop with this id" action={<Link to="/console/shops">Back to shops</Link>}>
            It may have been typed wrong. Pick the shop from the list instead.
          </Empty>
        ) : (
          <ErrorNote error={shop.error} retry={() => shop.refetch()} />
        )
      ) : (
        <ShopPage d={shop.data} />
      )}
    </>
  )
}

function ShopPage({ d }: { d: CustomerDetail }) {
  const c = d.customer
  const blocked = c.sender_tier === 'blocked'
  return (
    <>
      <div className="shop-head">
        <PageHeader
          title={
            <>
              {c.shop_name} {blocked && <Tag tone="khata">Blocked</Tag>}
            </>
          }
        >
          <BlockControl id={c.customer_id} name={c.shop_name} blocked={blocked} />
        </PageHeader>
        <dl className="shop-facts">
          {c.contact_name && (
            <div>
              <dt>Contact</dt>
              <dd>{c.contact_name}</dd>
            </div>
          )}
          <div>
            <dt>Area</dt>
            <dd>{c.area}</dd>
          </div>
          <div>
            <dt>Kind of shop</dt>
            <dd>{TIER_LABEL[c.tier] ?? c.tier}</dd>
          </div>
          <div>
            <dt>WhatsApp</dt>
            <dd>
              <a href={`https://wa.me/${c.wa_id}`} target="_blank" rel="noreferrer">
                {phone(c.wa_id)}
              </a>
            </dd>
          </div>
          <div>
            <dt>Writes in</dt>
            <dd>{LANGUAGE_LABEL[c.preferred_language] ?? c.preferred_language}</dd>
          </div>
          <div>
            <dt>Orders so far</dt>
            <dd>{n(d.order_count)}</dd>
          </div>
        </dl>
      </div>

      {blocked && (
        <p className="shop-blocked-note" role="status">
          <Ban aria-hidden />
          This number is blocked. Its messages are not turned into orders and it gets no replies.
        </p>
      )}

      <div className="stack">
        <Khata id={c.customer_id} ledger={d.ledger} />
        <div className="grid-2">
          <UsualItems d={d} />
          <RecentOrders d={d} />
        </div>
        <div className="grid-2">
          <TaughtPhrases id={c.customer_id} />
          <Recommendations id={c.customer_id} />
        </div>
      </div>
    </>
  )
}

function BlockControl({ id, name, blocked }: { id: string; name: string; blocked: boolean }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [asking, setAsking] = useState(false)
  const change = useMutation({
    mutationFn: () => api.patch(`/api/v1/customers/${id}`, { sender_tier: blocked ? 'known' : 'blocked' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['customers'] })
      toast(blocked ? `${name} is unblocked. Their next message is read as usual.` : `${name} is blocked.`, blocked ? 'patti' : 'khata')
      setAsking(false)
    },
    onError: (err) => toast(problem(err, blocked ? 'Could not unblock' : 'Could not block'), 'khata'),
  })

  if (!asking) {
    return (
      <Button variant={blocked ? 'quiet' : 'danger'} onClick={() => setAsking(true)}>
        {blocked ? 'Unblock shop' : 'Block shop'}
      </Button>
    )
  }
  return (
    <div className="shop-block" role="group" aria-label={blocked ? 'Confirm unblock' : 'Confirm block'}>
      <p>
        {blocked
          ? 'Messages from this number will be read and turned into orders again.'
          : 'Messages from this number will be ignored: no orders, no replies. You can unblock later.'}
      </p>
      <div className="shop-block-row">
        <Button variant="ghost" size="sm" onClick={() => setAsking(false)} autoFocus>
          Keep as is
        </Button>
        <Button variant={blocked ? 'primary' : 'danger'} size="sm" busy={change.isPending} onClick={() => change.mutate()}>
          {blocked ? 'Yes, unblock' : 'Yes, block this number'}
        </Button>
      </div>
    </div>
  )
}

function Khata({ id, ledger }: { id: string; ledger: Ledger }) {
  const [editing, setEditing] = useState(false)
  const limit = ledger.credit_limit.paise ?? 0
  const out = ledger.outstanding.paise ?? 0
  const overdue = ledger.overdue.paise ?? 0
  const headroom = ledger.headroom.paise ?? 0
  const used = limit > 0 ? out / limit : 0

  return (
    <section className="khata" aria-labelledby="khata-title">
      <div className="khata-title">
        <h2 id="khata-title">
          Khata <span>खाता</span>
        </h2>
        <span className="small muted">As of {day(ledger.as_of)}</span>
      </div>
      <dl className="khata-figs">
        <div>
          <dt>Credit limit</dt>
          <dd className="figure-sm">{limit > 0 ? ledger.credit_limit.display : 'Cash only'}</dd>
        </div>
        <div>
          <dt>Outstanding</dt>
          <dd className="figure-sm">{ledger.outstanding.display}</dd>
        </div>
        <div className={overdue > 0 ? 'is-khata' : undefined}>
          <dt>Overdue</dt>
          <dd className="figure-sm">{overdue > 0 ? ledger.overdue.display : 'Nothing'}</dd>
          {overdue > 0 && <span className="small">oldest {ledger.oldest_overdue_days} days late</span>}
        </div>
        <div className={headroom > 0 ? 'is-patti' : 'is-khata'}>
          <dt>Headroom</dt>
          <dd className="figure-sm">{ledger.headroom.display}</dd>
        </div>
        <div>
          <dt>Credit days</dt>
          <dd className="figure-sm">{ledger.credit_days}</dd>
        </div>
      </dl>
      {limit > 0 && (
        <div className="khata-head-meter">
          <Meter value={out} max={limit} tone={overdue > 0 ? 'khata' : used > 0.85 ? 'haldi' : 'carbon'} label="Credit used" />
          <p>
            {Math.round(used * 100)}% of the limit is used.{' '}
            {headroom > 0 ? `New orders up to ${ledger.headroom.display} pass the credit check.` : 'New orders will be held for your approval.'}
          </p>
        </div>
      )}

      {ledger.open_invoices.length === 0 ? (
        <p className="muted">No open bills. This shop owes you nothing right now.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Bill</th>
                <th>Issued</th>
                <th>Due</th>
                <th className="right">Amount</th>
                <th className="right">Paid</th>
                <th className="right">Balance</th>
                <th className="right">Late by</th>
              </tr>
            </thead>
            <tbody>
              {ledger.open_invoices.map((inv) => (
                <tr key={inv.invoice_id}>
                  <td>{inv.invoice_id}</td>
                  <td>{day(inv.issued_on)}</td>
                  <td>{day(inv.due_on)}</td>
                  <td className="right">{inv.amount.display}</td>
                  <td className="right">{inv.paid.display}</td>
                  <td className="right">
                    <strong>{inv.outstanding.display}</strong>
                  </td>
                  <td className="right">
                    {inv.days_overdue > 0 ? <span className="khata-late">{inv.days_overdue} days</span> : <span className="muted">Not due</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="khata-terms">
        {editing ? (
          <CreditTerms id={id} ledger={ledger} onDone={() => setEditing(false)} />
        ) : (
          <div className="khata-terms-actions">
            <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
              Change credit terms
            </Button>
            <Link to={`/console/money?tab=payments&shop=${id}`} className="btn btn-ghost btn-sm">
              Record payment
            </Link>
          </div>
        )}
      </div>
    </section>
  )
}

function CreditTerms({ id, ledger, onDone }: { id: string; ledger: Ledger; onDone: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [limit, setLimit] = useState(String((ledger.credit_limit.paise ?? 0) / 100))
  const [days, setDays] = useState(String(ledger.credit_days))
  const [error, setError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: (body: { credit_limit_paise: number; credit_days: number }) =>
      api.put<{ credit_limit: { display: string }; credit_days: number }>(`/api/v1/customers/${id}/credit`, body),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['customers'] })
      toast(`Credit terms saved: ${r.credit_limit.display}, ${r.credit_days} days.`, 'patti')
      onDone()
    },
    onError: (err) => setError(problem(err, 'The credit terms were not saved')),
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    const paise = limit.trim() ? toPaise(limit) : 0
    if (paise === null) return setError('Write the credit limit in rupees, like 75000.')
    const d = Number(days)
    if (!Number.isInteger(d) || d < 0 || d > 180) return setError('Credit days should be a whole number from 0 to 180.')
    save.mutate({ credit_limit_paise: paise, credit_days: d })
  }

  return (
    <form onSubmit={submit} aria-label="Credit terms">
      <Field label="Credit limit (₹)" hint="0 means cash only">
        <input inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} autoFocus />
      </Field>
      <Field label="Credit days" hint="Bills already issued keep their due dates">
        <input type="number" min={0} max={180} value={days} onChange={(e) => setDays(e.target.value)} />
      </Field>
      <div className="khata-terms-actions">
        <Button type="submit" variant="primary" busy={save.isPending}>
          Save terms
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
      {error && (
        <p className="form-problem" role="alert">
          {error}
        </p>
      )}
    </form>
  )
}

function UsualItems({ d }: { d: CustomerDetail }) {
  return (
    <Panel title="Usual items" aside={d.usual_items.length > 0 && <span className="small muted">{d.usual_items.length} items</span>}>
      {d.usual_items.length === 0 ? (
        <Empty title="No buying history yet">Once this shop's orders are approved, what they buy most shows here.</Empty>
      ) : (
        <ul className="shop-list">
          {d.usual_items.map((it) => (
            <li key={it.sku_id}>
              <div className="shop-list-main">
                <strong>{it.name}</strong>
                <div className="small muted">Last ordered {day(it.last_ordered_on)}</div>
              </div>
              <div className="shop-list-side">
                <b>{n(it.median_qty_pieces)} pcs</b> usually
                <div>
                  {n(it.times_ordered)} {it.times_ordered === 1 ? 'order' : 'orders'}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

function RecentOrders({ d }: { d: CustomerDetail }) {
  const shown = d.recent_orders.slice(0, 10)
  return (
    <Panel
      title="Recent orders"
      aside={
        d.order_count > shown.length && (
          <Link to={`/console/orders?q=${encodeURIComponent(d.customer.customer_id)}`} className="small">
            All {n(d.order_count)} orders
          </Link>
        )
      }
    >
      {shown.length === 0 ? (
        <Empty title="No orders yet">When this shop sends an order on WhatsApp it shows here.</Empty>
      ) : (
        <ul className="shop-list">
          {shown.map((o) => (
            <li key={o.order_id}>
              <div className="shop-list-main">
                <Link to={`/console/orders/${o.order_id}`}>
                  <strong>{o.order_id}</strong>
                </Link>
                <div className="small muted">
                  {when(o.created_at)}, {o.line_count} {o.line_count === 1 ? 'line' : 'lines'}
                </div>
              </div>
              <div className="shop-list-side">
                <b>{o.subtotal.display ?? rupees(o.subtotal.paise)}</b>
                <div>
                  <StatusTag status={o.status} />
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

function TaughtPhrases({ id }: { id: string }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [adding, setAdding] = useState(false)
  const aliases = useQuery({
    queryKey: ['customers', id, 'aliases'],
    queryFn: () => api.get<{ items: Alias[] }>(`/api/v1/customers/${id}/aliases`),
  })
  const forget = useMutation({
    mutationFn: (phrase: string) => api.del(`/api/v1/customers/${id}/aliases${qs({ phrase })}`),
    onSuccess: (_r, phrase) => {
      qc.invalidateQueries({ queryKey: ['customers', id, 'aliases'] })
      toast(`Forgot "${phrase}".`)
    },
    onError: (err) => toast(problem(err, 'Could not remove the phrase'), 'khata'),
  })

  return (
    <Panel
      title="Taught phrases"
      aside={
        !adding &&
        (aliases.data?.items.length ?? 0) > 0 && (
          <Button size="sm" variant="ghost" onClick={() => setAdding(true)}>
            Teach a phrase
          </Button>
        )
      }
    >
      <p className="small muted" style={{ marginBottom: 10 }}>
        Words this shop uses for a product. The matcher reads them from their next message on.
      </p>
      {aliases.isPending ? (
        <Loading />
      ) : aliases.isError ? (
        <ErrorNote error={aliases.error} retry={() => aliases.refetch()} />
      ) : aliases.data.items.length === 0 ? (
        !adding && (
          <Empty title="No phrases taught" action={<Button size="sm" onClick={() => setAdding(true)}>Teach a phrase</Button>}>
            If they write "laal wala sabun" and mean one soap, teach it once.
          </Empty>
        )
      ) : (
        <ul className="shop-list">
          {aliases.data.items.map((a) => (
            <li key={a.phrase}>
              <div className="shop-list-main">
                <span className="phrase">{a.phrase}</span>
                <div className="small muted">{a.name ?? a.sku_id}</div>
              </div>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Forget "${a.phrase}"`}
                title="Forget this phrase"
                busy={forget.isPending && forget.variables === a.phrase}
                onClick={() => forget.mutate(a.phrase)}
              >
                <Trash2 aria-hidden />
              </Button>
            </li>
          ))}
        </ul>
      )}
      {adding && <TeachPhrase id={id} onDone={() => setAdding(false)} />}
    </Panel>
  )
}

function TeachPhrase({ id, onDone }: { id: string; onDone: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [phrase, setPhrase] = useState('')
  const [search, setSearch] = useState('')
  const [sku, setSku] = useState<Sku | null>(null)
  const [error, setError] = useState<string | null>(null)
  const term = useDeferredValue(search.trim())
  const results = useQuery({
    queryKey: ['catalogue', 'search', term],
    queryFn: () => api.get<Paged<Sku>>(`/api/v1/catalogue${qs({ q: term, limit: 8 })}`),
    enabled: term.length >= 2,
  })
  const teach = useMutation({
    mutationFn: (body: { phrase: string; sku_id: string }) => api.post(`/api/v1/customers/${id}/aliases`, body),
    onSuccess: (_r, body) => {
      qc.invalidateQueries({ queryKey: ['customers', id, 'aliases'] })
      toast(`Taught "${body.phrase}" for ${sku?.name ?? body.sku_id}.`, 'patti')
      onDone()
    },
    onError: (err) => setError(problem(err, 'The phrase was not saved')),
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    if (!phrase.trim()) return setError('Write the phrase the shop uses.')
    if (!sku) return setError('Search for the product and pick it from the list.')
    teach.mutate({ phrase: phrase.trim(), sku_id: sku.sku_id })
  }

  return (
    <form className="alias-form" onSubmit={submit}>
      <Field label="Their phrase" hint="As they write it, in any script">
        <input maxLength={80} value={phrase} onChange={(e) => setPhrase(e.target.value)} placeholder="laal wala sabun" autoFocus />
      </Field>
      {sku ? (
        <div className="sku-chosen">
          <span>{sku.name}</span>
          <Button type="button" size="sm" variant="ghost" onClick={() => setSku(null)}>
            Change
          </Button>
        </div>
      ) : (
        <Field label="Means this product">
          <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search the catalogue, like maggi" />
        </Field>
      )}
      {!sku && term.length >= 2 && (
        results.isPending ? (
          <Loading label="Searching" />
        ) : results.isError ? (
          <ErrorNote error={results.error} />
        ) : results.data.items.length === 0 ? (
          <p className="small muted">Nothing in the catalogue matches "{term}".</p>
        ) : (
          <div className="sku-pick" role="group" aria-label="Pick a product">
            {results.data.items.slice(0, 8).map((s) => (
              <button type="button" key={s.sku_id} onClick={() => setSku(s)}>
                <span>{s.name}</span>
                <span className="muted">{s.pack_size}</span>
              </button>
            ))}
          </div>
        )
      )}
      {error && (
        <p className="form-problem" role="alert">
          {error}
        </p>
      )}
      <div className="khata-terms-actions">
        <Button type="submit" variant="primary" busy={teach.isPending}>
          Teach phrase
        </Button>
        <Button type="button" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

function Recommendations({ id }: { id: string }) {
  const recs = useQuery({
    queryKey: ['customers', id, 'recommendations'],
    queryFn: () => api.get<{ customer_id: string; total: number; items: Recommendation[] }>(`/api/v1/insights/recommendations/${id}`),
  })
  return (
    <Panel title="Worth offering">
      {recs.isPending ? (
        <Loading />
      ) : recs.isError ? (
        <ErrorNote error={recs.error} retry={() => recs.refetch()} />
      ) : recs.data.items.length === 0 ? (
        <Empty title="Nothing to suggest yet">
          Suggestions come from what similar shops in the same area buy and this one does not. There are none for this shop right now.
        </Empty>
      ) : (
        <ul className="shop-list">
          {recs.data.items.map((r) => (
            <li key={r.sku_id}>
              <div className="shop-list-main">
                <strong>{r.name}</strong>
                <div className="small muted">{r.reason}</div>
              </div>
              <div className="shop-list-side">
                <b>{n(r.similar_shops)}</b> {r.similar_shops === 1 ? 'similar shop buys it' : 'similar shops buy it'}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
