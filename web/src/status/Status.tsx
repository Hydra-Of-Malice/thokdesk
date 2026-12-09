import { ArrowUpRight } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Wordmark } from '../components/Wordmark'
import { formatPhone } from '../landing/guest'
import type { Stats } from '../lib/types'
import { useSecondsSince, useStatusHealth, useStatusMeta, useStatusStats } from './useStatus'
import '../landing/landing.css'
import './status.css'

const CI_URL = 'https://github.com/Hydra-Of-Malice/thokdesk/actions'

type Tone = 'up' | 'down' | 'wait'

interface Check {
  name: string
  tone: Tone
  state: string
  detail: string
}

function CheckRow({ check }: { check: Check }) {
  return (
    <li className="st-check">
      <span className={`st-dot is-${check.tone}`} aria-hidden />
      <span className="st-name">{check.name}</span>
      <span className="st-state">{check.state}</span>
      <span className="st-detail">{check.detail}</span>
    </li>
  )
}

function secs(value: number | null | undefined): string {
  return value == null ? 'not measured' : `${value} s`
}

function Models({ stats }: { stats: Stats }) {
  const models = stats.models
  const entries = Object.entries(models?.by_model ?? {})
  if (!models || entries.length === 0) {
    return <p className="st-empty">No calls measured yet.</p>
  }
  const rb = models.readback_seconds
  return (
    <>
      <div className="st-table-wrap">
        <table className="st-table">
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Calls</th>
              <th scope="col">Median ms</th>
            </tr>
          </thead>
          <tbody>
            {entries.map(([name, m]) => (
              <tr key={name}>
                <th scope="row" className="num">
                  {name}
                </th>
                <td className="num">{m.calls}</td>
                <td className="num">{m.median_ms}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <dl className="st-facts">
        <div>
          <dt>Failed model calls</dt>
          <dd className="num">{models.failed_calls}</dd>
        </div>
        <div>
          <dt>Message to read-back, orders measured</dt>
          <dd className="num">{rb.n}</dd>
        </div>
        <div>
          <dt>Read-back median</dt>
          <dd className="num">{secs(rb.median)}</dd>
        </div>
        <div>
          <dt>Read-back p95</dt>
          <dd className="num">{secs(rb.p95)}</dd>
        </div>
      </dl>
    </>
  )
}

function OrdersPerDay({ stats }: { stats: Stats }) {
  const days = stats.per_day
  if (days.length === 0) return <p className="st-empty">The API returned no days.</p>
  const max = Math.max(...days.map((d) => d.orders))
  return (
    <ul className="st-bars">
      {days.map((d) => (
        <li key={d.date} className="st-bar-row">
          <span className="st-bar-date num">{d.date}</span>
          <span className="st-bar-track" aria-hidden>
            <span className="st-bar" style={{ width: max > 0 ? `${(d.orders / max) * 100}%` : '0%' }} />
          </span>
          <span className="st-bar-n num">{d.orders}</span>
        </li>
      ))}
    </ul>
  )
}

export default function Status() {
  const health = useStatusHealth()
  const meta = useStatusMeta()
  const stats = useStatusStats()

  const checkedAt = Math.max(
    health.dataUpdatedAt,
    health.errorUpdatedAt,
    meta.dataUpdatedAt,
    meta.errorUpdatedAt,
    stats.dataUpdatedAt,
    stats.errorUpdatedAt,
  )
  const seconds = useSecondsSince(checkedAt)

  const h = health.data
  const api: Check = h
    ? {
        name: 'API',
        tone: h.status === 'ok' ? 'up' : 'down',
        state: h.status === 'ok' ? 'Up' : h.status,
        detail: [
          `${h.mode} mode`,
          `WhatsApp ${h.whatsapp ? 'configured' : 'not configured'}`,
          h.kill_switch === undefined ? null : `kill switch ${h.kill_switch ? 'on' : 'off'}`,
          `queue ${h.queue}`,
          h.error ?? null,
        ]
          .filter(Boolean)
          .join(' · '),
      }
    : health.isError
      ? { name: 'API', tone: 'down', state: 'Unreachable', detail: 'GET /health did not answer.' }
      : { name: 'API', tone: 'wait', state: 'Checking', detail: '' }

  const guest = meta.data?.guest_demo
  const demo: Check = meta.data
    ? guest?.enabled
      ? {
          name: 'WhatsApp demo',
          tone: 'up',
          state: 'On',
          detail: guest.number ? formatPhone(guest.number) : 'No number returned',
        }
      : { name: 'WhatsApp demo', tone: 'down', state: 'Off', detail: 'The API reports the guest demo as not enabled.' }
    : meta.isError
      ? { name: 'WhatsApp demo', tone: 'down', state: 'Unknown', detail: 'GET /api/v1/meta did not answer, so the demo state could not be read.' }
      : { name: 'WhatsApp demo', tone: 'wait', state: 'Checking', detail: '' }

  const site: Check = { name: 'Website', tone: 'up', state: 'Up', detail: 'This page rendered in your browser.' }

  return (
    <div className="ld st">
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="ld-nav">
        <div className="ld-nav-in">
          <Link to="/" aria-label="ThokDesk home" className="ld-nav-brand">
            <Wordmark />
          </Link>
          <div className="ld-nav-cta">
            <Link to="/brief" className="btn btn-sm btn-ghost ld-nav-demo">
              Brief
            </Link>
            <Link to="/console" className="btn btn-sm btn-primary">
              Open console
            </Link>
          </div>
        </div>
      </header>

      <main id="main" className="st-main">
        <section className="ld-section st-intro">
          <h1>Status</h1>
          <p>
            Each figure on this page comes from a live response of the ThokDesk API. When a response is missing, the page says so instead of
            showing zeros.
          </p>
          <p className="st-checked" role="status">
            {seconds === null ? 'Checking…' : `Checked ${seconds} s ago`} · refreshes every 30 s
          </p>
        </section>

        <section className="ld-section" aria-labelledby="st-checks">
          <h2 id="st-checks" className="st-h2">
            Service checks
          </h2>
          <ul className="st-checks">
            <CheckRow check={api} />
            <CheckRow check={demo} />
            <CheckRow check={site} />
          </ul>
        </section>

        <section className="ld-section" aria-labelledby="st-models">
          <h2 id="st-models" className="st-h2">
            Models, last 7 days
          </h2>
          {stats.data ? (
            <Models stats={stats.data} />
          ) : (
            <p className="st-empty">{stats.isError ? 'Model figures unavailable: GET /api/v1/stats did not answer.' : 'Loading…'}</p>
          )}
        </section>

        <section className="ld-section" aria-labelledby="st-orders">
          <h2 id="st-orders" className="st-h2">
            Orders per day, last 7 days
          </h2>
          {stats.data ? (
            <OrdersPerDay stats={stats.data} />
          ) : (
            <p className="st-empty">{stats.isError ? 'Order figures unavailable: GET /api/v1/stats did not answer.' : 'Loading…'}</p>
          )}
          <p className="st-note">Orders in the demo desk are synthetic demo data, counted by UTC day.</p>
        </section>

        <section className="ld-section" aria-labelledby="st-links">
          <h2 id="st-links" className="st-h2">
            Links
          </h2>
          <ul className="st-links">
            <li>
              <a href={CI_URL} className="ld-link">
                GitHub Actions CI <ArrowUpRight aria-hidden />
              </a>
            </li>
            <li>
              <a href="/api/docs" className="ld-link">
                API docs <ArrowUpRight aria-hidden />
              </a>
            </li>
            <li>
              <Link to="/brief" className="ld-link">
                Brief
              </Link>
            </li>
          </ul>
        </section>
      </main>

      <footer className="ld-foot">
        <div className="ld-foot-in">
          <Wordmark />
          <div className="ld-foot-text">
            <p>Shops, sellers and orders on these pages are synthetic demo data.</p>
          </div>
          <nav aria-label="Footer">
            <a href="/privacy">Privacy</a>
          </nav>
        </div>
      </footer>
    </div>
  )
}
