import { useMemo, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { CircleAlert, CircleCheck, Plug } from 'lucide-react'
import { api } from '../../lib/api'
import { humanize, n, when } from '../../lib/format'
import { describe, useLive } from '../../lib/live'
import type { AuditEntry, Meta } from '../../lib/types'
import { Button, Empty, ErrorNote, Loading, Tag } from '../../components/ui'

const PAGE = 50

/** Event groups the owner filters by. Values are the audit event names the server writes. */
const GROUPS: { label: string; events: string }[] = [
  { label: 'Everything', events: '' },
  {
    label: 'Your decisions',
    events: 'owner_approved,owner_rejected,owner_edited,owner_override,owner_decision,approval_credit_override_used,kill_switch,owner_setting_changed',
  },
  { label: 'Shop messages', events: 'inbound,button_tap,customer_confirmed,button_rejected' },
  { label: 'Replies', events: 'outbound,delivery_status_failed' },
  { label: 'Money', events: 'invoice_issued,invoice_voided,payment_recorded,payments_allocated,payment_reminder_sent' },
]

interface AuditPage {
  items: AuditEntry[]
  next: number
}

/**
 * The audit log, newest first. The server pages forward from a sequence number, so each page
 * asks for the PAGE entries that end just before the previous page began.
 */
function useAuditPages(events: string, orderId: string, head: number) {
  // A filtered view is sparse, so it reads the first 500 matches in one go; the full log
  // pages backwards from the newest entry the live stream has seen.
  const filtered = !!events || !!orderId
  return useInfiniteQuery({
    queryKey: ['audit', 'log', events, orderId, filtered ? 0 : head > 0],
    enabled: filtered || head > 0,
    initialPageParam: filtered ? 0 : Math.max(0, head - PAGE),
    queryFn: async ({ pageParam }) => {
      const q = new URLSearchParams({ after: String(pageParam), limit: String(filtered ? 500 : PAGE) })
      if (events) q.set('event', events)
      if (orderId) q.set('order_id', orderId)
      const page = await api.get<AuditPage>(`/api/v1/audit?${q}`)
      return { ...page, from: pageParam as number }
    },
    getNextPageParam: (last) => (filtered || last.from <= 0 ? undefined : Math.max(0, last.from - PAGE)),
  })
}

export function AuditLog() {
  const live = useLive()
  const [group, setGroup] = useState('')
  const [orderInput, setOrderInput] = useState('')
  const [orderId, setOrderId] = useState('')
  const pages = useAuditPages(group, orderId, live.head)

  const rows = useMemo(() => {
    const seen = new Set<number>()
    const all: AuditEntry[] = []
    for (const p of pages.data?.pages ?? [])
      for (const e of p.items) {
        if (seen.has(e.seq)) continue
        seen.add(e.seq)
        all.push(e)
      }
    return all.sort((a, b) => b.seq - a.seq)
  }, [pages.data])

  function submit(e: FormEvent) {
    e.preventDefault()
    setOrderId(orderInput.trim().toUpperCase())
  }

  return (
    <section className="audit-section" aria-labelledby="audit-title">
      <header className="blocked-section-head">
        <h2 id="audit-title">Audit log</h2>
        {live.head > 0 && <span className="muted small">{n(live.head)} entries recorded</span>}
      </header>
      <p className="muted small blocked-explain">
        Every step the desk and you take, in order. Each entry is hashed with the one before it, which is what the chain check above verifies on
        the server.
      </p>

      <div className="audit-tools">
        <div className="tabs" role="group" aria-label="Show">
          {GROUPS.map((g) => (
            <button key={g.label} type="button" className={g.events === group ? 'tab is-on' : 'tab'} aria-pressed={g.events === group} onClick={() => setGroup(g.events)}>
              {g.label}
            </button>
          ))}
        </div>
        <form className="audit-order" onSubmit={submit} role="search">
          <label htmlFor="audit-order" className="sr-only">
            Order id
          </label>
          <input id="audit-order" className="input" placeholder="Order id, e.g. TD-7K2N" value={orderInput} onChange={(e) => setOrderInput(e.target.value)} />
          <Button size="sm" variant="quiet" type="submit">
            Filter
          </Button>
          {orderId && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setOrderId('')
                setOrderInput('')
              }}
            >
              Clear
            </Button>
          )}
        </form>
      </div>

      {pages.isLoading || (!pages.data && live.head === 0 && !orderId && !group) ? (
        <Loading label="Reading the audit log" />
      ) : pages.error ? (
        <ErrorNote error={pages.error} retry={() => pages.refetch()} />
      ) : !rows.length ? (
        <Empty title="Nothing recorded here">{orderId ? `No entries for ${orderId} in this view.` : 'No entries match this view yet.'}</Empty>
      ) : (
        <div className="panel audit-panel">
          <ol className="audit-list">
            {rows.map((e) => (
              <li key={e.seq} className={e.event === 'outbound' && e.payload.released === false ? 'is-bad' : undefined}>
                <span className="audit-seq num">#{e.seq}</span>
                <span className="audit-what">
                  <strong>{describe(e)}</strong>
                  <code>{e.event}</code>
                </span>
                {e.order_id ? (
                  <Link to={`/console/orders/${e.order_id}`} className="audit-order-link num">
                    {e.order_id}
                  </Link>
                ) : (
                  <span />
                )}
                <time dateTime={e.at} title={new Date(e.at).toLocaleString('en-IN')} className="audit-at">
                  {when(e.at)}
                </time>
              </li>
            ))}
          </ol>
          {pages.hasNextPage && (
            <div className="audit-more">
              <Button size="sm" variant="quiet" onClick={() => pages.fetchNextPage()} busy={pages.isFetchingNextPage}>
                Show older entries
              </Button>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

interface Failure {
  seq: number
  at: string
  code: number
  title: string
  details: string | null
  hint: string | null
  message_id: string
}

interface WaHealth {
  configured: boolean
  can_send_message?: string | null
  app_subscribed?: boolean
  errors?: { entity: string | null; code: number | null; description: string | null; solution: string | null }[]
  phone_number?: Record<string, unknown>
}

/** WhatsApp delivery failures the server kept, and Meta's view of the sending number. */
export function Delivery({ meta }: { meta: Meta | undefined }) {
  const failures = useQuery({
    queryKey: ['outbound', 'failures'],
    queryFn: () => api.get<{ items: Failure[] }>('/api/v1/outbound/failures?limit=20'),
    refetchInterval: 60_000,
  })
  const health = useQuery({
    queryKey: ['whatsapp', 'health'],
    queryFn: () => api.get<WaHealth>('/api/v1/whatsapp/health'),
    enabled: !!meta?.whatsapp,
    staleTime: 5 * 60_000,
    retry: false,
  })
  const items = failures.data?.items ?? []

  return (
    <section className="audit-section" aria-labelledby="delivery-title">
      <header className="blocked-section-head">
        <h2 id="delivery-title">WhatsApp delivery</h2>
      </header>

      <div className="delivery-grid">
        <div className="panel delivery-health">
          <h3>
            <Plug aria-hidden /> Sending number
          </h3>
          {!meta?.whatsapp ? (
            <p className="muted small">WhatsApp is not configured here. Shops reach the desk through the web chat only.</p>
          ) : health.isLoading ? (
            <Loading label="Asking Meta" />
          ) : health.error ? (
            <ErrorNote error={health.error} retry={() => health.refetch()} />
          ) : health.data && !health.data.configured ? (
            <p className="muted small">The business account id is not set, so Meta cannot be asked about this number.</p>
          ) : health.data ? (
            <ul className="delivery-checks">
              <li>
                {health.data.can_send_message === 'AVAILABLE' ? <CircleCheck aria-hidden className="ok" /> : <CircleAlert aria-hidden className="bad" />}
                Can send messages: {humanize(String(health.data.can_send_message ?? 'unknown'))}
              </li>
              <li>
                {health.data.app_subscribed ? <CircleCheck aria-hidden className="ok" /> : <CircleAlert aria-hidden className="bad" />}
                Webhook {health.data.app_subscribed ? 'subscribed' : 'not subscribed'}
              </li>
              {(health.data.errors ?? []).map((e, i) => (
                <li key={i}>
                  <CircleAlert aria-hidden className="bad" />
                  <span>
                    {e.description ?? 'Error'} {e.solution && <span className="muted">{e.solution}</span>}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>

        <div className="panel delivery-failures">
          <h3>Replies that did not reach a shop</h3>
          {failures.isLoading ? (
            <Loading />
          ) : failures.error ? (
            <ErrorNote error={failures.error} retry={() => failures.refetch()} />
          ) : !items.length ? (
            <p className="muted small">None recorded. Every reply the gate released was accepted for delivery.</p>
          ) : (
            <ul className="delivery-list">
              {items.map((f) => (
                <li key={f.seq}>
                  <div>
                    <Tag tone="khata">{f.code}</Tag> <strong>{f.title}</strong>
                  </div>
                  {f.details && <p className="small">{f.details}</p>}
                  {f.hint && <p className="small muted">{f.hint}</p>}
                  <time className="small muted" dateTime={f.at}>
                    {when(f.at)}
                  </time>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  )
}
