import clsx from 'clsx'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw, X } from 'lucide-react'
import { Button, Empty, ErrorNote, Loading, PageHeader, Panel, Tabs, useToast } from '../../components/ui'
import { api, qs } from '../../lib/api'
import { compactRupees, day, humanize, n, pct } from '../../lib/format'
import { useMeta } from '../../lib/queries'
import type { Customer, Money, Paged, Sku } from '../../lib/types'
import { SkuSearch } from './Stock'
import { Trend } from './Trend'
import './insights.css'
import { ShopNote } from '../ShopBits'

interface ShareRow {
  area: string
  name: string
  pieces: number
  value: Money
  share: number
}

interface DormantShop {
  customer_id: string
  name: string
  area: string
  tier: string
  last_on: string
  days_since_purchase: number
  usual_items: { sku_id: string; name: string; times: number; pieces: number }[]
}

interface Recommendation {
  sku_id: string
  name: string
  similar_shops: number
  reason: string
}

interface Together {
  sku_id: string
  name: string
  shops_buying_both: number
  lift: number
}

interface Listing<T> {
  total: number
  items: T[]
}

type ShareBy = 'brand' | 'category'

const DORMANT_DAYS = [7, 14, 30, 60, 90]

export default function Insights() {
  const toast = useToast()
  const qc = useQueryClient()
  const resync = useMutation({
    mutationFn: () => api.post<{ shops: number; skus: number; purchases: number }>('/api/v1/insights/resync'),
    onSuccess: (r) => {
      toast(`Rebuilt from ${n(r.purchases)} purchase records across ${n(r.shops)} shops and ${n(r.skus)} products.`, 'patti')
      qc.invalidateQueries({ queryKey: ['insights'] })
    },
    onError: (e) => toast(e instanceof Error ? e.message : 'Could not rebuild insights.', 'khata'),
  })

  return (
    <div className="in-page">
      <ShopNote />
      <PageHeader
        title="Insights"
        lead="What sells where, which shops have gone quiet, and what to offer each shop next. Worked out from every purchase on record."
      >
        <Button onClick={() => resync.mutate()} busy={resync.isPending}>
          <RefreshCw aria-hidden /> Rebuild insights
        </Button>
      </PageHeader>

      <div className="stack">
        <Trend />
        <ShareOfSales />
        <div className="grid-2">
          <DormantShops />
          <Recommendations />
        </div>
        <BoughtTogether />
      </div>
    </div>
  )
}

// Share of sales -------------------------------------------------------------------------

function ShareOfSales() {
  const meta = useMeta()
  const [by, setBy] = useState<ShareBy>('brand')
  const [area, setArea] = useState('')
  const q = useQuery({
    queryKey: ['insights', 'share', by, area],
    queryFn: () => api.get<Listing<ShareRow>>(`/api/v1/insights/share${qs({ by, area })}`),
    placeholderData: (prev) => prev,
  })

  // Without an area the server returns one ranking per area; fold them into one.
  const { rows, total, rest, restCount } = useMemo(() => {
    const sums = new Map<string, { value: number; pieces: number }>()
    for (const r of q.data?.items ?? []) {
      const cur = sums.get(r.name) ?? { value: 0, pieces: 0 }
      cur.value += r.value.paise ?? 0
      cur.pieces += r.pieces
      sums.set(r.name, cur)
    }
    const totalValue = [...sums.values()].reduce((a, b) => a + b.value, 0)
    const ranked = [...sums.entries()]
      .map(([name, v]) => ({ name, value: v.value, pieces: v.pieces, share: totalValue ? v.value / totalValue : 0 }))
      .sort((a, b) => b.value - a.value)
    const top = ranked.slice(0, 10)
    const tail = ranked.slice(10)
    return {
      rows: top,
      total: totalValue,
      rest: tail.reduce((a, b) => a + b.value, 0),
      restCount: tail.length,
    }
  }, [q.data])

  const max = rows[0]?.value ?? 1
  const label = (name: string) => (by === 'category' ? humanize(name) : name)

  return (
    <Panel className="in-share">
      <header className="in-share-head">
        <div>
          <h2>Share of sales</h2>
          <p className="muted small">
            {area || 'All areas'}, {total > 0 ? <span className="num">{compactRupees(total)}</span> : '—'} sold
          </p>
        </div>
        <div className="in-share-tools">
          <Tabs
            value={by}
            onChange={setBy}
            options={[
              { value: 'brand', label: 'By brand' },
              { value: 'category', label: 'By category' },
            ]}
          />
          <select className="input in-select" aria-label="Area" value={area} onChange={(e) => setArea(e.target.value)}>
            <option value="">All areas</option>
            {(meta.data?.areas ?? []).map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </div>
      </header>

      {q.isError ? (
        <ErrorNote error={q.error} retry={() => q.refetch()} />
      ) : q.isLoading ? (
        <Loading />
      ) : rows.length === 0 ? (
        <Empty title="No sales here yet">No shop in {area || 'any area'} has a purchase on record.</Empty>
      ) : (
        <ol className={clsx('in-bars', q.isFetching && 'is-stale')} aria-label={`Share of sales ${by === 'brand' ? 'by brand' : 'by category'}`}>
          {rows.map((r, i) => (
            <li key={r.name} className={clsx(i === 0 && 'is-lead')}>
              <span className="in-bar-rank" aria-hidden>
                {i + 1}
              </span>
              <span className="in-bar-name">{label(r.name)}</span>
              <span className="in-bar-track">
                <span className="in-bar-ink" style={{ width: `${(r.value / max) * 100}%` }} />
              </span>
              <span className="in-bar-pct">{pct(r.share, r.share < 0.1 ? 1 : 0)}</span>
              <span className="in-bar-value num">{compactRupees(r.value)}</span>
            </li>
          ))}
          {restCount > 0 && (
            <li className="is-rest">
              <span className="in-bar-rank" aria-hidden />
              <span className="in-bar-name">
                {n(restCount)} more {by === 'brand' ? (restCount === 1 ? 'brand' : 'brands') : restCount === 1 ? 'category' : 'categories'}
              </span>
              <span className="in-bar-track">
                <span className="in-bar-ink" style={{ width: `${Math.min(1, rest / max) * 100}%` }} />
              </span>
              <span className="in-bar-pct">{pct(total ? rest / total : 0, 1)}</span>
              <span className="in-bar-value num">{compactRupees(rest)}</span>
            </li>
          )}
        </ol>
      )}
    </Panel>
  )
}

// Dormant shops --------------------------------------------------------------------------

function DormantShops() {
  const [days, setDays] = useState(7)
  const q = useQuery({
    queryKey: ['insights', 'dormant', days],
    queryFn: () => api.get<Listing<DormantShop> & { as_of: string }>(`/api/v1/insights/dormant?days=${days}`),
    placeholderData: (prev) => prev,
  })
  const items = q.data?.items ?? []
  const shorter = DORMANT_DAYS.filter((d) => d < days).at(-1)

  return (
    <Panel
      title="Shops gone quiet"
      aside={
        <select className="input in-select in-select-sm" aria-label="Quiet for at least" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {DORMANT_DAYS.map((d) => (
            <option key={d} value={d}>
              {d}+ days
            </option>
          ))}
        </select>
      }
    >
      {q.isError ? (
        <ErrorNote error={q.error} retry={() => q.refetch()} />
      ) : q.isLoading ? (
        <Loading />
      ) : items.length === 0 ? (
        <Empty
          title={`Every shop ordered in the last ${days} days`}
          action={
            shorter ? (
              <Button size="sm" variant="ghost" onClick={() => setDays(shorter)}>
                Look at {shorter} days instead
              </Button>
            ) : undefined
          }
        />
      ) : (
        <ul className="in-list">
          {items.map((s) => (
            <li key={s.customer_id} className="in-dormant">
              <div className="in-dormant-head">
                <Link to={`/console/shops/${encodeURIComponent(s.customer_id)}`} className="in-shop">
                  {s.name}
                </Link>
                <span className={clsx('in-days', s.days_since_purchase >= 30 ? 'is-khata' : s.days_since_purchase >= 14 && 'is-haldi')}>
                  {n(s.days_since_purchase)} days
                </span>
              </div>
              <p className="small muted">
                {s.area}, last order {day(s.last_on)}
              </p>
              {s.usual_items.length > 0 && (
                <p className="small in-usual">
                  Usually takes {s.usual_items.slice(0, 3).map((u) => u.name).join(', ')}
                  {s.usual_items.length > 3 && ` and ${s.usual_items.length - 3} more`}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

// Recommendations ------------------------------------------------------------------------

function Recommendations() {
  const shops = useQuery({
    queryKey: ['customers', 'list', 'all'],
    queryFn: () => api.get<Paged<Customer>>('/api/v1/customers?limit=200'),
    staleTime: 60_000,
  })
  const [picked, setPicked] = useState('')
  const list = useMemo(
    () => [...(shops.data?.items ?? [])].sort((a, b) => a.shop_name.localeCompare(b.shop_name)),
    [shops.data],
  )
  const customerId = picked || list[0]?.customer_id || ''
  const index = list.findIndex((c) => c.customer_id === customerId)
  const shop = list[index]
  const next = list.length > 1 ? list[(index + 1) % list.length] : undefined
  const q = useQuery({
    queryKey: ['insights', 'recommendations', customerId],
    queryFn: () => api.get<Listing<Recommendation>>(`/api/v1/insights/recommendations/${encodeURIComponent(customerId)}`),
    enabled: !!customerId,
  })
  const items = q.data?.items ?? []

  return (
    <Panel
      title="What to offer next"
      aside={
        <select
          className="input in-select in-select-sm in-select-shop"
          aria-label="Shop"
          value={customerId}
          onChange={(e) => setPicked(e.target.value)}
          disabled={!list.length}
        >
          {list.map((c) => (
            <option key={c.customer_id} value={c.customer_id}>
              {c.shop_name}
            </option>
          ))}
        </select>
      }
    >
      {shop && (
        <p className="small muted in-note">
          Products that other {shop.tier} shops in {shop.area} buy and {shop.shop_name} has never ordered.
        </p>
      )}
      {shops.isError ? (
        <ErrorNote error={shops.error} retry={() => shops.refetch()} />
      ) : q.isError ? (
        <ErrorNote error={q.error} retry={() => q.refetch()} />
      ) : shops.isLoading || q.isLoading ? (
        <Loading />
      ) : items.length === 0 ? (
        <Empty
          title="Nothing new to suggest"
          action={
            next ? (
              <Button size="sm" variant="ghost" onClick={() => setPicked(next.customer_id)}>
                Try {next.shop_name}
              </Button>
            ) : undefined
          }
        >
          Shops like this one buy the same things it already buys.
        </Empty>
      ) : (
        <ul className="in-list">
          {items.map((r) => (
            <li key={r.sku_id} className="in-rec">
              <span className="in-rec-name">{r.name}</span>
              <span className="small muted">{r.reason}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}

// Bought together ------------------------------------------------------------------------

function BoughtTogether() {
  const [sku, setSku] = useState<Pick<Sku, 'sku_id' | 'name'> | null>(null)
  const q = useQuery({
    queryKey: ['insights', 'together', sku?.sku_id],
    queryFn: () => api.get<Listing<Together>>(`/api/v1/insights/together/${encodeURIComponent(sku!.sku_id)}`),
    enabled: !!sku,
  })
  const items = (q.data?.items ?? []).slice(0, 12)
  const maxLift = Math.max(1, ...items.map((t) => t.lift))

  return (
    <Panel title="Bought together">
      <div className="in-together-pick">
        <div className="in-together-search">
          <SkuSearch onPick={(s) => setSku(s)} placeholder="Pick a product to see what goes with it" label="Product" />
        </div>
        {sku && (
          <span className="in-picked">
            {sku.name}
            <button onClick={() => setSku(null)} aria-label={`Clear ${sku.name}`}>
              <X aria-hidden />
            </button>
          </span>
        )}
      </div>
      {!sku ? (
        <p className="muted small in-note">
          Lift tells you how much more often shops that buy one product also buy the other, compared with shops in general. Above 1× means they go
          together.
        </p>
      ) : q.isError ? (
        <ErrorNote error={q.error} retry={() => q.refetch()} />
      ) : q.isLoading ? (
        <Loading />
      ) : items.length === 0 ? (
        <Empty title="No pairings yet">No shop has bought {sku.name} with anything else.</Empty>
      ) : (
        <div className="table-wrap">
          <table className="table in-together">
            <thead>
              <tr>
                <th>Goes with</th>
                <th className="right">Shops buying both</th>
                <th>Lift</th>
              </tr>
            </thead>
            <tbody>
              {items.map((t) => (
                <tr key={t.sku_id}>
                  <td>
                    <button className="in-link" onClick={() => setSku({ sku_id: t.sku_id, name: t.name })}>
                      {t.name}
                    </button>
                  </td>
                  <td className="right num">{n(t.shops_buying_both)}</td>
                  <td>
                    <span className="in-lift">
                      <span className="in-lift-track">
                        <span style={{ width: `${(t.lift / maxLift) * 100}%` }} />
                      </span>
                      <b>{t.lift.toFixed(1)}×</b>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}
