import clsx from 'clsx'
import { Link } from 'react-router-dom'
import { OrderSlip } from '../../components/OrderSlip'
import { Bars, Empty, ErrorNote, Loading, Panel } from '../../components/ui'
import { compactRupees, day, LANGUAGE_LABEL, INPUT_LABEL, n, pct, time } from '../../lib/format'
import { describe, useLive } from '../../lib/live'
import { useMeta, useQueue, useShowGuests, useStats } from '../../lib/queries'
import { useShop } from '../shop'
import './today.css'

function greeting() {
  const h = new Date().getHours()
  if (h < 12) return 'Good morning'
  if (h < 17) return 'Good afternoon'
  return 'Good evening'
}

export default function Today() {
  const meta = useMeta()
  const stats = useStats(30)
  const queue = useQueue()
  const live = useLive()
  const { shop } = useShop()

  const s = stats.data
  const [guestsShown] = useShowGuests()
  // Guest WhatsApp demo orders stay in Approvals, behind a toggle; Today shows the real desk.
  const owned = (queue.data?.items ?? []).filter((o) => guestsShown || !o.guest)
  const first = owned[0]
  const waiting = owned.length

  return (
    <div className="today">
      <section className="today-hero">
        <h1>
          {queue.data ? (
            waiting === 0 ? (
              <>{greeting()}. Nothing waits for you right now.</>
            ) : (
              <>
                {greeting()}. <span className="today-big">{waiting}</span> {waiting === 1 ? 'order needs' : 'orders need'} your tap
                {s && s.value.awaiting_approval.paise ? <>, worth {compactRupees(s.value.awaiting_approval.paise)}</> : null}.
              </>
            )
          ) : queue.error ? (
            <>{greeting()}. The approval queue did not load.</>
          ) : (
            <>{greeting()}. Checking what waits for you.</>
          )}
        </h1>
        {waiting > 0 && (
          <Link to="/console/queue" className="btn btn-primary btn-lg">
            Start approving
          </Link>
        )}
      </section>

      {stats.isLoading && <Loading />}
      {stats.error && <ErrorNote error={stats.error} retry={() => stats.refetch()} />}

      {s && (
        <section className="today-figures" aria-label="Last 30 days">
          <Figure label="Orders in 30 days" value={n(s.orders.total)} note={`${n(s.orders.booked)} booked, ${n(s.orders.open)} open`} />
          <Figure label="Approved value" value={compactRupees(s.value.approved.paise ?? 0)} note={s.value.average_approved_order.paise ? `${compactRupees(s.value.average_approved_order.paise)} per order` : 'No approvals yet'} />
          <Figure
            label="Lines read without asking"
            value={pct(s.lines.coverage)}
            note={`${n(s.lines.auto_accepted)} of ${n(s.lines.total)} product lines`}
          />
          <Figure
            label="Replies stopped by the guard"
            value={n(s.blocked_replies)}
            note={shop ? 'Counted for the whole desk, not per shop' : s.blocked_replies ? 'Review them in Guard' : 'Every reply passed'}
            tone={s.blocked_replies ? 'khata' : undefined}
          />
        </section>
      )}

      <div className="today-grid">
        <div className="stack">
          <section className="today-next" aria-labelledby="today-next">
            <header className="panel-head">
              <h2 id="today-next">Next in line</h2>
              {waiting > 1 ? (
                <Link to="/console/queue" className="today-link">
                  See all {waiting}
                </Link>
              ) : null}
            </header>
            {queue.isLoading ? (
              <div className="panel">
                <Loading label="Loading the approval queue" />
              </div>
            ) : queue.error && !queue.data ? (
              <ErrorNote error={queue.error} retry={() => queue.refetch()} />
            ) : first ? (
              <OrderSlip key={first.order_id} summary={first} />
            ) : (
              <div className="panel">
                <Empty
                  title="The queue is empty"
                  action={
                    <Link to="/demo" className="btn btn-quiet btn-md">
                      Send a test order from the demo
                    </Link>
                  }
                >
                  When a shop confirms its read-back, the order appears here.
                </Empty>
              </div>
            )}
          </section>

          {s && (
            <Panel title="Orders per day" aside={<span className="muted small">{day(s.window.from)} to {day(s.window.to)}</span>}>
              <Bars
                label="Orders per day over the last 30 days"
                height={140}
                data={s.per_day.map((d) => ({ key: d.date, value: d.orders, label: day(d.date), hint: `${d.orders} orders` }))}
              />
            </Panel>
          )}
        </div>

        <div className="stack">
          <Panel title="As it happens" aside={<span className={clsx('today-live', live.connected && 'is-on')}>{live.connected ? 'Live' : 'Connecting'}</span>}>
            {live.feed.length === 0 ? (
              <p className="muted small">
                Every message, decision and reply shows up here the moment it happens. Try the <Link to="/demo">live demo</Link>.
              </p>
            ) : (
              <ol className="feed">
                {live.feed.slice(0, 14).map((e) => (
                  <li key={e.seq} className={clsx(e.event === 'outbound' && e.payload.released === false && 'is-bad')}>
                    <time>{time(e.at)}</time>
                    <span>
                      {describe(e)}
                      {e.order_id && (
                        <>
                          {' '}
                          <Link to={`/console/orders/${e.order_id}`}>{e.order_id}</Link>
                        </>
                      )}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </Panel>

          {s && (
            <Panel title="How orders arrive">
              <Mix title="Format" data={s.mix.input_kind} labels={INPUT_LABEL} />
              <Mix title="Language" data={s.mix.language} labels={LANGUAGE_LABEL} />
            </Panel>
          )}

          {meta.data && (
            <p className="today-foot muted small">
              {meta.data.mode === 'live'
                ? 'Reading with live models.'
                : 'Running offline with stand-in models. Numbers and prices still come from your rate card.'}
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

function Figure({ label, value, note, tone }: { label: string; value: string; note: string; tone?: 'khata' }) {
  return (
    <div className={clsx('fig', tone && `fig-${tone}`)}>
      <span className="fig-value num">{value}</span>
      <span className="fig-label">{label}</span>
      <span className="fig-note">{note}</span>
    </div>
  )
}

function Mix({ title, data, labels }: { title: string; data: Record<string, number>; labels: Record<string, string> }) {
  const total = Object.values(data).reduce((a, b) => a + b, 0)
  const entries = Object.entries(data).sort((a, b) => b[1] - a[1])
  if (!total) return null
  return (
    <div className="mix">
      <span className="mix-title">{title}</span>
      <div className="mix-bar" role="img" aria-label={`${title}: ${entries.map(([k, v]) => `${labels[k] ?? k} ${v}`).join(', ')}`}>
        {entries.map(([k, v], i) => (
          <span key={k} style={{ flex: v }} className={`mix-${i % 4}`} />
        ))}
      </div>
      <ul className="mix-keys">
        {entries.map(([k, v], i) => (
          <li key={k}>
            <i className={`mix-${i % 4}`} />
            {labels[k] ?? k} <b>{Math.round((v / total) * 100)}%</b>
          </li>
        ))}
      </ul>
    </div>
  )
}
