import { ArrowUpRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useHealth, useLiveStats } from '../lib/queries'

const UNAVAILABLE = 'Live data unavailable'

/** "Last order 5 minutes ago": the largest whole unit, from the API's ISO time. */
function ago(iso: string, now: number): string {
  const minutes = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60_000))
  if (minutes < 1) return 'less than a minute ago'
  const unit = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'} ago`
  if (minutes < 60) return unit(minutes, 'minute')
  if (minutes < 60 * 24) return unit(Math.floor(minutes / 60), 'hour')
  return unit(Math.floor(minutes / (60 * 24)), 'day')
}

/** Slim proof strip: every figure comes from a live response and links to its source. */
export function LiveStrip() {
  const health = useHealth()
  const stats = useLiveStats()
  const h = health.data
  const s = stats.data

  const apiText = h
    ? `${h.status === 'ok' ? 'API up' : `API ${h.status}`} · ${h.mode} mode · WhatsApp ${h.whatsapp ? 'connected' : 'not connected'} · queue ${h.queue}`
    : health.isError
      ? UNAVAILABLE
      : '…'
  const channel = s?.mix.channel ?? {}
  const ok = h?.status === 'ok'

  return (
    <section className="live" aria-labelledby="live-title">
      <h2 className="live-label" id="live-title">
        <span className={`live-dot${ok ? ' is-up' : ''}${health.isError || (h && !ok) ? ' is-down' : ''}`} aria-hidden />
        Live now
      </h2>
      <ul className="live-figs" aria-live="off">
        <li>
          <a href="/health" className="live-fig">
            <span className="live-k">API</span>
            <span className="live-v">{apiText}</span>
          </a>
        </li>
        <li>
          <a href="/api/v1/stats?days=7" className="live-fig">
            <span className="live-k">Orders, last 7 days</span>
            <span className="live-v num">{s ? s.orders.total : stats.isError ? UNAVAILABLE : '…'}</span>
          </a>
        </li>
        <li>
          <a href="/api/v1/stats?days=7" className="live-fig">
            <span className="live-k">WhatsApp / web chat</span>
            <span className="live-v num">
              {s ? `${channel.whatsapp ?? 0} / ${channel.webchat ?? 0}` : stats.isError ? UNAVAILABLE : '…'}
            </span>
          </a>
        </li>
        <li>
          <a href="/api/v1/stats?days=7" className="live-fig">
            <span className="live-k">Value approved</span>
            <span className="live-v num">{s ? (s.value.approved.display ?? 'not available') : stats.isError ? UNAVAILABLE : '…'}</span>
          </a>
        </li>
        <li>
          <a href="/api/v1/stats?days=7" className="live-fig">
            <span className="live-k">Last order</span>
            <span className="live-v">
              {s ? (s.last_order_at ? ago(s.last_order_at, stats.dataUpdatedAt) : 'No orders yet') : stats.isError ? UNAVAILABLE : '…'}
            </span>
          </a>
        </li>
      </ul>
      <Link to="/console" className="ld-link live-more">
        Open console <ArrowUpRight aria-hidden />
      </Link>
    </section>
  )
}
