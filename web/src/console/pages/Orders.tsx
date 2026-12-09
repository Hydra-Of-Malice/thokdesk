import clsx from 'clsx'
import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, PackageCheck, Search, Truck, X } from 'lucide-react'
import { api, ApiError } from '../../lib/api'
import { INPUT_LABEL, LANGUAGE_LABEL, STATUS_LABEL, humanize, n, when } from '../../lib/format'
import { useFulfilment, useOrders } from '../../lib/queries'
import type { OpsMetrics, OrderStatus, OrderSummary } from '../../lib/types'
import { Button, Empty, ErrorNote, Loading, PageHeader, Panel, Reasons, StatusTag, useToast } from '../../components/ui'
import { StorefrontTags } from '../ShopBits'
import { useShop } from '../shop'
import './orders.css'

const PAGE = 25
/** When searching by name we pull the newest orders in one go and filter them here. */
const SEARCH_WINDOW = 200

const GROUPS: { label: string; statuses: OrderStatus[] }[] = [
  { label: 'Needs you', statuses: ['awaiting_owner_approval', 'held'] },
  { label: 'With the shop', statuses: ['needs_clarification', 'awaiting_customer_confirmation'] },
  { label: 'Done', statuses: ['approved', 'dispatched', 'delivered'] },
  { label: 'Closed', statuses: ['rejected', 'cancelled', 'expired'] },
]
const KNOWN = new Set<string>(GROUPS.flatMap((g) => g.statuses).concat('received'))

/** Quick views for the clerk: what to send out, and what is on the road. */
const VIEWS = [
  { status: 'approved' as const, label: 'To dispatch', icon: PackageCheck },
  { status: 'dispatched' as const, label: 'Out for delivery', icon: Truck },
]

function useOps() {
  return useQuery({
    queryKey: ['ops'],
    queryFn: () => api.get<OpsMetrics>('/ops/metrics'),
    refetchInterval: 30_000,
  })
}

function matches(o: OrderSummary, q: string): boolean {
  const needle = q.toLowerCase()
  return [o.shop_name, o.area, o.order_id, o.customer_id].some((v) => v?.toLowerCase().includes(needle))
}

export default function Orders() {
  const [params, setParams] = useSearchParams()
  const selected = useMemo(
    () => (params.get('status') ?? '').split(',').filter((s): s is OrderStatus => KNOWN.has(s)),
    [params],
  )
  const q = params.get('q') ?? ''
  const page = Math.max(0, Number(params.get('page') ?? '0') || 0)

  const trimmed = q.trim()
  const byCustomerId = /^c\d+$/i.test(trimmed)
  const searching = trimmed !== '' && !byCustomerId

  const query = useOrders({
    status: selected.length ? selected.join(',') : undefined,
    customer_id: byCustomerId ? trimmed.toUpperCase() : undefined,
    limit: searching ? SEARCH_WINDOW : PAGE,
    offset: searching ? 0 : page * PAGE,
  })
  const ops = useOps()
  const { shop } = useShop()
  // The desk-wide counts would not match a single shop's list, so they are left out then.
  const counts = shop ? undefined : ops.data?.orders.by_status
  const fulfil = useFulfilment()
  const toast = useToast()
  const fulfilView = selected.length > 0 && selected.every((s) => s === 'approved' || s === 'dispatched')

  async function advance(o: OrderSummary) {
    const step = o.status === 'approved' ? 'dispatch' : 'deliver'
    try {
      await fulfil.mutateAsync({ orderId: o.order_id, step, version: o.version })
      toast(
        step === 'dispatch' ? `Order ${o.order_id} dispatched. ${o.shop_name ?? 'The shop'} is told.` : `Order ${o.order_id} delivered.`,
        'patti',
      )
    } catch (e) {
      toast(
        e instanceof ApiError && e.status === 409
          ? `Order ${o.order_id} changed since this list loaded. It has been refreshed; try again.`
          : e instanceof Error
            ? e.message
            : 'Could not update the order',
        'khata',
      )
    }
  }

  function update(next: { status?: OrderStatus[]; q?: string; page?: number }) {
    const p = new URLSearchParams(params)
    if (next.status !== undefined) {
      if (next.status.length) p.set('status', next.status.join(','))
      else p.delete('status')
    }
    if (next.q !== undefined) {
      if (next.q) p.set('q', next.q)
      else p.delete('q')
    }
    const nextPage = next.page ?? 0
    if (nextPage > 0) p.set('page', String(nextPage))
    else p.delete('page')
    setParams(p, { replace: true })
  }

  function toggle(s: OrderStatus) {
    update({ status: selected.includes(s) ? selected.filter((x) => x !== s) : [...selected, s] })
  }

  function toggleGroup(group: OrderStatus[]) {
    const allOn = group.every((s) => selected.includes(s))
    update({
      status: allOn ? selected.filter((s) => !group.includes(s)) : [...new Set([...selected, ...group])],
    })
  }

  // Rows and paging, either straight from the server or from the filtered search window.
  const data = query.data
  const filtered = searching && data ? data.items.filter((o) => matches(o, trimmed)) : null
  const total = filtered ? filtered.length : (data?.total ?? 0)
  const rows = filtered ? filtered.slice(page * PAGE, page * PAGE + PAGE) : (data?.items ?? [])
  const from = total ? page * PAGE + 1 : 0
  const to = Math.min(total, page * PAGE + rows.length)
  const narrowed = selected.length > 0 || trimmed !== ''

  return (
    <>
      <PageHeader title="Orders" lead="Every order your shops have sent, newest change first." />

      <div className="orders-filters">
        <div className="orders-views" role="group" aria-label="Fulfilment views">
          {VIEWS.map((v) => {
            const on = selected.length === 1 && selected[0] === v.status
            const Icon = v.icon
            return (
              <button
                type="button"
                key={v.status}
                className={clsx('oview', on && 'is-on')}
                aria-pressed={on}
                onClick={() => update({ status: on ? [] : [v.status] })}
              >
                <Icon aria-hidden />
                {v.label}
                {counts && <em>{n(counts[v.status] ?? 0)}</em>}
              </button>
            )
          })}
        </div>
        <div className="ochip-groups" role="group" aria-label="Filter by status">
          <button
            type="button"
            className={clsx('ochip ochip-all', !selected.length && 'is-on')}
            aria-pressed={!selected.length}
            onClick={() => update({ status: [] })}
          >
            All
            {ops.data && !shop && <em>{n(ops.data.orders.total)}</em>}
          </button>
          {GROUPS.map((g) => {
            const allOn = g.statuses.every((s) => selected.includes(s))
            return (
              <div className="ochip-group" key={g.label}>
                <button
                  type="button"
                  className={clsx('ochip-group-label', allOn && 'is-on')}
                  aria-pressed={allOn}
                  onClick={() => toggleGroup(g.statuses)}
                  title={`Show every "${g.label.toLowerCase()}" status`}
                >
                  {g.label}
                </button>
                <div className="ochip-row">
                  {g.statuses.map((s) => {
                    const on = selected.includes(s)
                    const c = counts?.[s] ?? 0
                    return (
                      <button
                        type="button"
                        key={s}
                        className={clsx('ochip', on && 'is-on', counts && !c && 'is-zero')}
                        aria-pressed={on}
                        onClick={() => toggle(s)}
                      >
                        {STATUS_LABEL[s]}
                        {counts && <em>{n(c)}</em>}
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          })}
        </div>

        <div className="orders-search">
          <Search aria-hidden />
          <input
            className="input"
            type="search"
            value={q}
            onChange={(e) => update({ q: e.target.value })}
            placeholder="Shop name, area, order no. or shop id"
            aria-label="Search orders by shop"
          />
          {q && (
            <button type="button" className="orders-search-clear" onClick={() => update({ q: '' })} aria-label="Clear search">
              <X aria-hidden />
            </button>
          )}
        </div>
      </div>

      <Panel flush className="orders-panel">
        {query.isLoading ? (
          <div className="orders-pad">
            <Loading label="Loading orders" />
          </div>
        ) : query.error ? (
          <div className="orders-pad">
            <ErrorNote error={query.error} retry={() => query.refetch()} />
          </div>
        ) : !rows.length ? (
          fulfilView && selected.length === 1 && !trimmed ? (
            <Empty title={selected[0] === 'approved' ? 'Nothing to dispatch' : 'Nothing out for delivery'}>
              {selected[0] === 'approved'
                ? 'Every booked order has left the godown. Orders you approve show up here until you mark them dispatched.'
                : 'No order is on the road. Dispatched orders wait here until you mark them delivered.'}
            </Empty>
          ) : narrowed ? (
            <Empty
              title="No orders match"
              action={
                <Button size="sm" variant="ghost" onClick={() => setParams(new URLSearchParams(), { replace: true })}>
                  Clear filters
                </Button>
              }
            >
              Nothing here for these filters{trimmed ? ` and “${trimmed}”` : ''}.
            </Empty>
          ) : (
            <Empty
              title="No orders yet"
              action={
                <Link to="/demo" className="btn btn-primary btn-md">
                  Send a test order from the live demo
                </Link>
              }
            >
              When a shop sends an order on WhatsApp it lands here, read back and priced.
            </Empty>
          )
        ) : (
          <>
            <div className="table-wrap">
              <table className="table orders-table">
                <thead>
                  <tr>
                    <th>Order</th>
                    <th>Shop</th>
                    <th>Status</th>
                    <th>Sent as</th>
                    <th className="right">Lines</th>
                    <th className="right">Subtotal</th>
                    <th>Why</th>
                    <th className="right">Updated</th>
                    {fulfilView && <th className="right">Next step</th>}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((o) => (
                    <tr key={o.order_id}>
                      <td data-label="Order">
                        <Link to={`/console/orders/${o.order_id}`} className="orders-id">
                          {o.order_id}
                        </Link>
                      </td>
                      <td data-label="Shop" className="orders-shop">
                        <strong>{o.shop_name ?? o.customer_id}</strong>
                        {o.area && <span>{o.area}</span>}
                        <StorefrontTags names={o.storefronts} />
                      </td>
                      <td data-label="Status">
                        <StatusTag status={o.status} />
                      </td>
                      <td data-label="Sent as" className="orders-kind">
                        {INPUT_LABEL[o.input_kind] ?? humanize(o.input_kind)}
                        <span>, {LANGUAGE_LABEL[o.language] ?? o.language}</span>
                      </td>
                      <td data-label="Lines" className="right num">
                        {n(o.line_count)}
                      </td>
                      <td data-label="Subtotal" className="right num orders-money">
                        {o.subtotal.display ?? '—'}
                      </td>
                      <td data-label="Why" className="orders-why">
                        <Reasons codes={o.reason_codes} skip={['customer_confirmed']} />
                      </td>
                      <td data-label="Updated" className="right muted orders-when">
                        <time dateTime={o.updated_at} title={new Date(o.updated_at).toLocaleString('en-IN')}>
                          {when(o.updated_at)}
                        </time>
                      </td>
                      {fulfilView && (
                        <td data-label="Next step" className="right orders-step">
                          {o.status === 'approved' || o.status === 'dispatched' ? (
                            <Button
                              size="sm"
                              variant="quiet"
                              onClick={() => advance(o)}
                              busy={fulfil.isPending && fulfil.variables?.orderId === o.order_id}
                              aria-label={`${o.status === 'approved' ? 'Mark dispatched' : 'Mark delivered'}: ${o.order_id}`}
                            >
                              {o.status === 'approved' ? 'Mark dispatched' : 'Mark delivered'}
                            </Button>
                          ) : null}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <footer className="orders-pager">
              <span className="small muted">
                {n(from)}–{n(to)} of {n(total)}
                {searching && data && data.total > SEARCH_WINDOW && ` (searched the newest ${n(SEARCH_WINDOW)})`}
                {query.isFetching && <span className="orders-refresh">, updating</span>}
              </span>
              <div className="orders-pager-btns">
                <Button size="sm" disabled={page === 0} onClick={() => update({ page: page - 1 })}>
                  <ChevronLeft aria-hidden /> Prev
                </Button>
                <Button size="sm" disabled={to >= total} onClick={() => update({ page: page + 1 })}>
                  Next <ChevronRight aria-hidden />
                </Button>
              </div>
            </footer>
          </>
        )}
      </Panel>
    </>
  )
}
