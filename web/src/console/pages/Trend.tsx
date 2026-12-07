import { useState } from 'react'
import { Bars, ErrorNote, Loading, Panel, Tabs } from '../../components/ui'
import { compactRupees, day, n, rupees } from '../../lib/format'
import { useStats } from '../../lib/queries'

type Window = '7' | '30' | '90'
type Measure = 'orders' | 'booked' | 'value'

/** Orders and booked value per day, by the day each order was created (UTC calendar days). */
export function Trend() {
  const [win, setWin] = useState<Window>('30')
  const [measure, setMeasure] = useState<Measure>('orders')
  const stats = useStats(Number(win))
  const s = stats.data

  const rows = s?.per_day ?? []
  const value = (d: (typeof rows)[number]) => (measure === 'orders' ? d.orders : measure === 'booked' ? d.approved : d.value_paise)
  const total = rows.reduce((sum, d) => sum + value(d), 0)
  const busiest = rows.reduce<(typeof rows)[number] | null>((best, d) => (!best || value(d) > value(best) ? d : best), null)
  const fmt = (v: number) => (measure === 'value' ? rupees(v) : n(v))
  const word = measure === 'orders' ? 'orders' : measure === 'booked' ? 'booked orders' : 'booked value'

  return (
    <Panel
      title="Over time"
      aside={
        <div className="tr-tools">
          <Tabs<Measure>
            value={measure}
            onChange={setMeasure}
            options={[
              { value: 'orders', label: 'Orders' },
              { value: 'booked', label: 'Booked' },
              { value: 'value', label: 'Booked value' },
            ]}
          />
          <Tabs<Window>
            value={win}
            onChange={setWin}
            options={[
              { value: '7', label: '7 d' },
              { value: '30', label: '30 d' },
              { value: '90', label: '90 d' },
            ]}
          />
        </div>
      }
    >
      {stats.isLoading ? (
        <Loading label="Counting orders" />
      ) : stats.error ? (
        <ErrorNote error={stats.error} retry={() => stats.refetch()} />
      ) : s ? (
        <>
          <dl className="tr-sum">
            <div>
              <dt>Total {word}</dt>
              <dd className="num">{fmt(total)}</dd>
            </div>
            <div>
              <dt>Daily average</dt>
              <dd className="num">{measure === 'value' ? compactRupees(Math.round(total / Math.max(1, rows.length))) : avgText(total / Math.max(1, rows.length))}</dd>
            </div>
            <div>
              <dt>Busiest day</dt>
              <dd>{busiest && value(busiest) > 0 ? `${day(busiest.date)}, ${fmt(value(busiest))}` : 'None yet'}</dd>
            </div>
          </dl>
          <Bars
            label={`${word} per day from ${day(s.window.from)} to ${day(s.window.to)}`}
            height={150}
            data={rows.map((d) => ({ key: d.date, value: value(d), label: day(d.date), hint: fmt(value(d)) }))}
          />
          <p className="tr-axis small muted">
            <span>{day(s.window.from)}</span>
            <span>By the day each order came in</span>
            <span>{day(s.window.to)}</span>
          </p>
        </>
      ) : null}
    </Panel>
  )
}

function avgText(v: number): string {
  if (v === 0) return '0'
  return v < 0.1 ? 'under 0.1' : v.toFixed(1)
}
