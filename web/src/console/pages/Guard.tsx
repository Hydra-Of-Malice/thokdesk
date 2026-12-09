import clsx from 'clsx'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { RefreshCw, ShieldCheck, ShieldX } from 'lucide-react'
import { api } from '../../lib/api'
import { humanize, n, time, when } from '../../lib/format'
import type { BlockedReply, OpsMetrics, Paged } from '../../lib/types'
import { Button, Empty, ErrorNote, Loading, PageHeader, Reasons, Slip, Tag } from '../../components/ui'
import { useMeta } from '../../lib/queries'
import { AuditLog, Delivery } from './AuditLog'
import './guard.css'
import { ShopNote } from '../ShopBits'

/** One stopped reply as /outbound/blocked returns it (text can be null in old audit rows). */
interface Blocked {
  seq?: number
  at?: string
  order_id: string | null
  text: string | null
  reasons: string[]
  violations: BlockedReply['violations']
}

const VIOLATION_LABEL: Record<string, string> = {
  unapproved_amount: 'A price no offer backs',
  unapproved_quantity: 'A quantity nobody approved',
  unapproved_promise: 'A promise you did not make',
  unapproved_sku: 'A product not on the order',
  secret_leak: 'Gave away something private',
  rude_tone: 'Rude tone',
}

function useOps() {
  return useQuery({
    queryKey: ['ops'],
    queryFn: () => api.get<OpsMetrics>('/ops/metrics'),
    refetchInterval: 15_000,
  })
}

function useBlocked(limit = 50) {
  return useQuery({
    queryKey: ['blocked', limit],
    queryFn: () => api.get<Paged<Blocked>>(`/api/v1/outbound/blocked?limit=${limit}`),
    refetchInterval: 30_000,
  })
}

function uptime(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  const m = Math.floor((s % 3600) / 60)
  if (d) return `${d} d ${h} h`
  if (h) return `${h} h ${m} min`
  if (m) return `${m} min`
  return `${s} s`
}

/** Wrap every offending fragment in a <mark>. Overlapping fragments are merged. */
function highlight(text: string, fragments: string[]): ReactNode[] {
  const lower = text.toLowerCase()
  const spans: [number, number][] = []
  for (const f of fragments) {
    const needle = f.trim().toLowerCase()
    if (!needle) continue
    let at = lower.indexOf(needle)
    while (at !== -1) {
      spans.push([at, at + needle.length])
      at = lower.indexOf(needle, at + needle.length)
    }
  }
  if (!spans.length) return [text]
  spans.sort((a, b) => a[0] - b[0])
  const merged: [number, number][] = []
  for (const s of spans) {
    const last = merged[merged.length - 1]
    if (last && s[0] <= last[1]) last[1] = Math.max(last[1], s[1])
    else merged.push([s[0], s[1]])
  }
  const out: ReactNode[] = []
  let cursor = 0
  merged.forEach(([a, b], i) => {
    if (a > cursor) out.push(text.slice(cursor, a))
    out.push(<mark key={i}>{text.slice(a, b)}</mark>)
    cursor = b
  })
  if (cursor < text.length) out.push(text.slice(cursor))
  return out
}

function Instrument({
  label,
  children,
  tone,
  className,
}: {
  label: string
  children: ReactNode
  tone?: 'khata' | 'haldi' | 'patti'
  className?: string
}) {
  return (
    <div className={clsx('gauge', tone && `is-${tone}`, className)}>
      <span className="gauge-label">{label}</span>
      <div className="gauge-value">{children}</div>
    </div>
  )
}

function Health() {
  const ops = useOps()
  if (ops.isLoading) return <Loading label="Checking the system" />
  if (ops.error) return <ErrorNote error={ops.error} retry={() => ops.refetch()} />
  const m = ops.data!
  const chainOk = m.audit_chain_ok
  return (
    <section className="guard-health" aria-label="System health">
      <div className={clsx('gh-chain', chainOk ? 'is-ok' : 'is-broken')}>
        {chainOk ? <ShieldCheck aria-hidden /> : <ShieldX aria-hidden />}
        <div>
          <strong>{chainOk ? 'Audit chain intact' : 'Audit chain broken'}</strong>
          <span>
            {chainOk
              ? 'Every recorded step links to the one before. Nothing has been changed after the fact.'
              : 'A recorded step does not match the one before it. Check the server before trusting the history.'}
          </span>
          <span className="gh-checked">Checked on the server at {time(new Date(ops.dataUpdatedAt).toISOString())}</span>
        </div>
        <Button size="sm" variant="quiet" className="gh-recheck" onClick={() => ops.refetch()} busy={ops.isFetching}>
          <RefreshCw aria-hidden /> Verify again
        </Button>
      </div>
      <div className="gh-row">
        <Instrument label="Incoming messages" tone={m.inbox.failed ? 'khata' : m.inbox.pending ? 'haldi' : 'patti'}>
          <span className="figure-sm">{n(m.inbox.pending)}</span>
          <span className="gauge-sub">
            waiting, {n(m.inbox.done)} done,{' '}
            <b className={clsx(m.inbox.failed > 0 && 'is-bad')}>{n(m.inbox.failed)} failed</b>
          </span>
        </Instrument>
        <Instrument label="Work queue" tone={m.worker.pending > 5 ? 'haldi' : 'patti'}>
          <span className="figure-sm">{n(m.worker.pending)}</span>
          <span className="gauge-sub">jobs waiting</span>
        </Instrument>
        <Instrument label="Delivery failures" tone={m.delivery_failures ? 'khata' : 'patti'}>
          <span className="figure-sm">{n(m.delivery_failures)}</span>
          <span className="gauge-sub">{m.delivery_failures ? 'replies that did not reach a shop' : 'every reply reached its shop'}</span>
        </Instrument>
        <Instrument label="Running for">
          <span className="figure-sm">{uptime(m.uptime_s)}</span>
          <span className="gauge-sub">version {m.version}</span>
        </Instrument>
        <Instrument label="Mode" tone={m.kill_switch ? 'khata' : !m.ready ? 'haldi' : 'patti'}>
          <span className="figure-sm">{m.mode === 'live' ? 'Live' : 'Offline'}</span>
          <span className="gauge-sub">
            {m.kill_switch ? 'Replies paused' : m.ready ? (m.whatsapp ? 'WhatsApp connected' : 'Web chat only') : 'Warming up'}
          </span>
        </Instrument>
      </div>
      {m.warmup_error && (
        <p className="gh-warn small">
          Warm-up problem: <span className="mono">{m.warmup_error}</span>
        </p>
      )}
    </section>
  )
}

function BlockedSlip({ item }: { item: Blocked }) {
  const text = item.text ?? ''
  const violations = item.violations ?? []
  return (
    <Slip number={item.seq} tone="khata" className="blocked">
      <header className="blocked-head">
        <Tag tone="khata">Not sent</Tag>
        <span className="small muted">
          {item.at ? (
            <time dateTime={item.at} title={new Date(item.at).toLocaleString('en-IN')}>
              Stopped {when(item.at)}
            </time>
          ) : (
            'Stopped'
          )}
          {item.order_id && (
            <>
              {', '}
              <Link to={`/console/orders/${item.order_id}`}>Order {item.order_id}</Link>
            </>
          )}
        </span>
      </header>

      {text ? (
        <blockquote className="blocked-text">{highlight(text, violations.map((v) => v.text))}</blockquote>
      ) : (
        <p className="muted small">The text of this reply was not kept.</p>
      )}

      <Reasons codes={item.reasons ?? []} />

      {violations.length > 0 && (
        <ul className="blocked-violations">
          {violations.map((v, i) => (
            <li key={i}>
              <strong>{VIOLATION_LABEL[v.kind] ?? humanize(v.kind)}</strong>
              {v.text && (
                <>
                  {' '}
                  <q>{v.text}</q>
                </>
              )}
              {v.detail && <span>{v.detail}</span>}
            </li>
          ))}
        </ul>
      )}
    </Slip>
  )
}

export default function Guard() {
  const blocked = useBlocked()
  const meta = useMeta()
  const items = blocked.data?.items ?? []
  return (
    <>
      <ShopNote />
      <PageHeader
        title="Guard"
        lead="Every reply to a shop passes two checks before it is sent. When one fails, the shop gets a neutral note and you see the message here."
      />

      <Health />

      <section className="blocked-section" aria-labelledby="blocked-title">
        <header className="blocked-section-head">
          <h2 id="blocked-title">Blocked replies</h2>
          {items.length > 0 && <span className="muted small">{n(items.length)} most recent</span>}
        </header>
        <p className="muted small blocked-explain">
          The first check refuses any price, quantity or promise you have not approved. The second reads the reply for
          tone and for anything private, like your costs.
        </p>

        {blocked.isLoading ? (
          <Loading label="Loading blocked replies" />
        ) : blocked.error ? (
          <ErrorNote error={blocked.error} retry={() => blocked.refetch()} />
        ) : !items.length ? (
          <Empty title="No replies blocked">Every message so far passed both checks.</Empty>
        ) : (
          <div className="blocked-list">
            {items.map((item, i) => (
              <div className="blocked-wrap" key={item.seq ?? i}>
                <BlockedSlip item={item} />
              </div>
            ))}
          </div>
        )}
      </section>
      <Delivery meta={meta.data} />
      <AuditLog />
    </>
  )
}
