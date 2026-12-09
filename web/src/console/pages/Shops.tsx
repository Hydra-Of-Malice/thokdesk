import { useDeferredValue, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Search, X } from 'lucide-react'
import { api, qs } from '../../lib/api'
import type { Customer } from '../../lib/types'
import { LANGUAGE_LABEL, n, rupees } from '../../lib/format'
import { useMeta } from '../../lib/queries'
import { Button, Empty, ErrorNote, Field, Loading, Meter, PageHeader, Panel, Tag, useToast } from '../../components/ui'
import './shops.css'
import { ShopNote } from '../ShopBits'

type CustomerList = { total: number; items: Customer[] }

const TIER_LABEL: Record<string, string> = {
  retailer: 'Retailer',
  wholesaler: 'Wholesaler',
  modern_trade: 'Modern trade',
}

/** Turns "12,500.50" or "₹ 800" into integer paise; null when it is not a sum of money. */
function toPaise(text: string): number | null {
  const clean = text.replace(/[₹,\s]/g, '')
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null
  return Math.round(Number(clean) * 100)
}

function useCustomerList(params: { q?: string; area?: string; overdue_only?: boolean } = {}) {
  return useQuery({
    queryKey: ['customers', 'list', params],
    queryFn: () => api.get<CustomerList>(`/api/v1/customers${qs(params)}`),
  })
}

export default function Shops() {
  const [q, setQ] = useState('')
  const [area, setArea] = useState('')
  const [overdueOnly, setOverdueOnly] = useState(false)
  const [registering, setRegistering] = useState(false)
  const search = useDeferredValue(q.trim())
  const meta = useMeta()
  const all = useCustomerList()
  const list = useCustomerList({ q: search, area, overdue_only: overdueOnly })
  const filtered = !!(search || area || overdueOnly)

  const summary = useMemo(() => {
    const items = all.data?.items ?? []
    let outstanding = 0
    let overdue = 0
    let late = 0
    for (const c of items) {
      outstanding += c.outstanding?.paise ?? 0
      overdue += c.overdue?.paise ?? 0
      if ((c.overdue?.paise ?? 0) > 0) late += 1
    }
    return { outstanding, overdue, late, count: items.length }
  }, [all.data])

  return (
    <>
      <ShopNote />
      <PageHeader title="Shops" lead="Every shop that orders from you, what they owe and how much credit they have left.">
        <Button variant="primary" onClick={() => setRegistering((v) => !v)} aria-expanded={registering}>
          {registering ? <X aria-hidden /> : <Plus aria-hidden />}
          {registering ? 'Close form' : 'Register shop'}
        </Button>
      </PageHeader>

      {registering && <RegisterShop areas={meta.data?.areas ?? []} onDone={() => setRegistering(false)} />}

      {all.data && (
        <dl className="shops-sum" aria-label="Across all shops">
          <div>
            <dt>Owed to you</dt>
            <dd className="figure">{rupees(summary.outstanding)}</dd>
            <span className="small muted">across {n(summary.count)} shops</span>
          </div>
          <div className={summary.overdue > 0 ? 'is-khata' : undefined}>
            <dt>Past due date</dt>
            <dd className="figure">{rupees(summary.overdue)}</dd>
            <span className="small muted">
              {summary.outstanding > 0 ? `${Math.round((summary.overdue / summary.outstanding) * 100)}% of what is owed` : 'Nothing owed'}
            </span>
          </div>
          <div className={summary.late > 0 ? 'is-khata' : undefined}>
            <dt>Shops with overdue bills</dt>
            <dd className="figure">{n(summary.late)}</dd>
            <button type="button" className="shops-sum-link" onClick={() => setOverdueOnly(true)} disabled={!summary.late || overdueOnly}>
              Show only these
            </button>
          </div>
        </dl>
      )}

      <div className="toolbar shops-tools">
        <label className="shops-search">
          <Search aria-hidden />
          <span className="sr-only">Search shops</span>
          <input
            className="input"
            type="search"
            placeholder="Search by shop, contact or number"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
        <label>
          <span className="sr-only">Area</span>
          <select className="input" value={area} onChange={(e) => setArea(e.target.value)}>
            <option value="">All areas</option>
            {meta.data?.areas.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </label>
        <label className="shops-toggle">
          <input type="checkbox" checked={overdueOnly} onChange={(e) => setOverdueOnly(e.target.checked)} />
          <span>Overdue only</span>
        </label>
        {list.data && (
          <span className="small muted shops-count">
            {filtered ? `${n(list.data.items.length)} of ${n(summary.count)} shops` : `${n(list.data.items.length)} shops`}
          </span>
        )}
      </div>

      <Panel flush>
        {list.isPending ? (
          <div style={{ padding: 20 }}>
            <Loading label="Loading shops" />
          </div>
        ) : list.isError ? (
          <div style={{ padding: 20 }}>
            <ErrorNote error={list.error} retry={() => list.refetch()} />
          </div>
        ) : list.data.items.length === 0 ? (
          filtered ? (
            <Empty
              title="No shop matches"
              action={
                <Button
                  variant="ghost"
                  onClick={() => {
                    setQ('')
                    setArea('')
                    setOverdueOnly(false)
                  }}
                >
                  Clear filters
                </Button>
              }
            >
              Try a shorter name, another area, or turn off "Overdue only".
            </Empty>
          ) : (
            <Empty
              title="No shops yet"
              action={
                <Button variant="primary" onClick={() => setRegistering(true)}>
                  Register shop
                </Button>
              }
            >
              Register a shop with its WhatsApp number and its next message comes in as a known customer.
            </Empty>
          )
        ) : (
          <div className="table-wrap">
            <table className="table shops-table">
              <thead>
                <tr>
                  <th>Shop</th>
                  <th>Area</th>
                  <th>Writes in</th>
                  <th className="right">Outstanding</th>
                  <th>Credit used</th>
                  <th className="right">Overdue</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((c) => (
                  <ShopRow key={c.customer_id} c={c} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  )
}

function ShopRow({ c }: { c: Customer }) {
  const out = c.outstanding?.paise ?? 0
  const limit = c.credit_limit?.paise ?? 0
  const overdue = c.overdue?.paise ?? 0
  const used = limit > 0 ? out / limit : 0
  return (
    <tr className={overdue > 0 ? 'is-overdue' : undefined}>
      <td>
        <Link to={`/console/shops/${c.customer_id}`} className="shop-name">
          {c.shop_name}
        </Link>
        {c.guest && (
          <>
            {' '}
            <Tag title="A visitor trying the desk on WhatsApp; synthetic shop">Guest</Tag>
          </>
        )}
        {c.sender_tier === 'blocked' && (
          <>
            {' '}
            <Tag tone="khata">Blocked</Tag>
          </>
        )}
        <div className="small muted">{c.contact_name ?? `+${c.wa_id}`}</div>
      </td>
      <td>{c.area}</td>
      <td>{LANGUAGE_LABEL[c.preferred_language] ?? c.preferred_language}</td>
      <td className="right shops-amt">{c.outstanding?.display ?? rupees(out)}</td>
      <td className="shops-meter">
        {limit > 0 ? (
          <>
            <Meter value={out} max={limit} tone={overdue > 0 ? 'khata' : used > 0.85 ? 'haldi' : 'carbon'} label={`Credit used by ${c.shop_name}`} />
            <span className="small muted">
              {Math.round(used * 100)}% of {c.credit_limit?.display}
            </span>
          </>
        ) : (
          <span className="small muted">Cash only</span>
        )}
      </td>
      <td className="right">
        {overdue > 0 ? (
          <span className="shops-overdue">
            <strong>{c.overdue?.display}</strong>
            <span className="small">{c.oldest_overdue_days} days late</span>
          </span>
        ) : (
          <span className="muted">None</span>
        )}
      </td>
    </tr>
  )
}

function RegisterShop({ areas, onDone }: { areas: string[]; onDone: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const navigate = useNavigate()
  const [form, setForm] = useState({
    shop_name: '',
    contact_name: '',
    wa_id: '',
    area: '',
    tier: 'retailer',
    preferred_language: 'hi-Latn',
    credit_limit: '',
    credit_days: '7',
  })
  const [problem, setProblem] = useState<string | null>(null)
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }))

  const create = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.post<Customer>('/api/v1/customers', body),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ['customers'] })
      toast(`${c.shop_name} is registered. Their next message comes in as a known shop.`, 'patti')
      onDone()
      navigate(`/console/shops/${c.customer_id}`)
    },
    onError: (err) => setProblem(`The shop was not saved: ${err instanceof Error ? err.message : 'the server did not answer'}.`),
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    setProblem(null)
    let wa = form.wa_id.replace(/[\s+()-]/g, '')
    if (/^\d{10}$/.test(wa)) wa = `91${wa}`
    if (!/^\d{8,15}$/.test(wa)) {
      setProblem('The WhatsApp number should be digits only, with the country code, like 919812345678.')
      return
    }
    const limit = form.credit_limit.trim() ? toPaise(form.credit_limit) : 0
    if (limit === null) {
      setProblem('Write the credit limit in rupees, like 50000.')
      return
    }
    const days = Number(form.credit_days || 0)
    if (!Number.isInteger(days) || days < 0 || days > 180) {
      setProblem('Credit days should be a whole number from 0 to 180.')
      return
    }
    create.mutate({
      shop_name: form.shop_name.trim(),
      contact_name: form.contact_name.trim() || null,
      wa_id: wa,
      area: form.area.trim(),
      tier: form.tier,
      preferred_language: form.preferred_language,
      credit_limit_paise: limit,
      credit_days: days,
    })
  }

  return (
    <Panel title="Register a shop" className="shops-register">
      <form onSubmit={submit} className="shops-form">
        <Field label="Shop name">
          <input required maxLength={120} value={form.shop_name} onChange={set('shop_name')} autoFocus />
        </Field>
        <Field label="Contact person" hint="Optional">
          <input maxLength={80} value={form.contact_name} onChange={set('contact_name')} />
        </Field>
        <Field label="WhatsApp number" hint="With country code. A 10-digit number gets 91 added.">
          <input required inputMode="numeric" value={form.wa_id} onChange={set('wa_id')} placeholder="919812345678" />
        </Field>
        <Field label="Area">
          <input required maxLength={80} list="shop-areas" value={form.area} onChange={set('area')} />
        </Field>
        <datalist id="shop-areas">
          {areas.map((a) => (
            <option key={a} value={a} />
          ))}
        </datalist>
        <Field label="Kind of shop">
          <select value={form.tier} onChange={set('tier')}>
            {Object.entries(TIER_LABEL).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Replies in">
          <select value={form.preferred_language} onChange={set('preferred_language')}>
            {Object.entries(LANGUAGE_LABEL).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Credit limit (₹)" hint="Leave empty for cash only">
          <input inputMode="decimal" value={form.credit_limit} onChange={set('credit_limit')} placeholder="50000" />
        </Field>
        <Field label="Credit days" hint="Days before a bill falls due">
          <input type="number" min={0} max={180} value={form.credit_days} onChange={set('credit_days')} />
        </Field>
        {problem && (
          <p className="form-problem" role="alert">
            {problem}
          </p>
        )}
        <div className="shops-form-actions">
          <Button type="submit" variant="primary" busy={create.isPending}>
            Register shop
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}
