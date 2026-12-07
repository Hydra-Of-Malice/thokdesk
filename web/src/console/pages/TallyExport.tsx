import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { api, download, qs } from '../../lib/api'
import type { Customer, Money as MoneyValue } from '../../lib/types'
import { n, when } from '../../lib/format'
import { Button, Field, Panel, useToast } from '../../components/ui'

type Target = 'tally' | 'csv'

interface Batch {
  batch_id: string
  target: Target
  created_at: string
  filters: { issued_from: string | null; issued_to: string | null; customer_id: string | null; include_exported: boolean }
  invoice_count: number
  amount: MoneyValue
}

interface ExportStatus {
  batches: Batch[]
  pending: Record<Target, number>
  voided_after_export: { target: Target; invoice_id: string; batch_id: string }[]
}

const LABEL: Record<Target, string> = { tally: 'Tally', csv: 'CSV' }

function bills(count: number): string {
  return `${n(count)} ${count === 1 ? 'bill' : 'bills'}`
}

/** "Export to Tally": approved bills as a Tally Prime import file or a flat CSV. */
export function TallyExport({ shops }: { shops: Customer[] }) {
  const toast = useToast()
  const client = useQueryClient()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [shop, setShop] = useState('')
  const [again, setAgain] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const status = useQuery({
    queryKey: ['exports'],
    queryFn: () => api.get<ExportStatus>('/api/v1/exports/batches?limit=20'),
  })

  const filters = qs({ from, to, customer_id: shop, include_exported: again })
  const backwards = Boolean(from && to && from > to)

  async function run(kind: Target | 'masters') {
    setBusy(kind)
    try {
      if (kind === 'masters') {
        await download('/api/v1/exports/tally-masters.xml', 'thokdesk-tally-masters.xml')
        toast('Masters file saved. Import it into Tally once, before the first bills.', 'patti')
        return
      }
      const path = kind === 'tally' ? `/api/v1/exports/tally.xml${filters}` : `/api/v1/exports/invoices.csv${filters}`
      const headers = await download(path, `thokdesk-${kind}.${kind === 'tally' ? 'xml' : 'csv'}`, (h) => h.get('X-Export-Count') === '0')
      const count = Number(headers.get('X-Export-Count') ?? 0)
      if (count === 0) {
        toast(again ? 'No bills in this range.' : `No new bills. Everything in this range is already in the ${LABEL[kind]} export.`)
      } else {
        toast(`${bills(count)} saved for ${kind === 'tally' ? 'Tally' : 'your billing software'}.`, 'patti')
      }
      await client.invalidateQueries({ queryKey: ['exports'] })
    } catch (err) {
      toast(err instanceof Error ? `Export failed: ${err.message}` : 'Export failed.', 'khata')
    } finally {
      setBusy(null)
    }
  }

  const last = (target: Target) => status.data?.batches.find((b) => b.target === target)
  const voided = status.data?.voided_after_export ?? []

  return (
    <Panel
      title="Export to Tally"
      className="money-export"
      aside={
        status.data && (
          <span className="small muted">
            {status.data.pending.tally > 0 ? `${bills(status.data.pending.tally)} not yet in Tally` : 'Tally is up to date'}
          </span>
        )
      }
    >
      <p className="money-export-lead">
        Download approved bills as a Tally Prime import file, so nobody types them in again. Each bill goes out once per
        format, so you can export every day without duplicates.
      </p>
      <div className="money-form">
        <Field label="From" hint="Bill date; leave empty for all">
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="To">
          <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </Field>
        <Field label="Shop">
          <select value={shop} onChange={(e) => setShop(e.target.value)}>
            <option value="">All shops</option>
            {shops.map((c) => (
              <option key={c.customer_id} value={c.customer_id}>
                {c.shop_name}
              </option>
            ))}
          </select>
        </Field>
        <label className="money-export-again">
          <input type="checkbox" checked={again} onChange={(e) => setAgain(e.target.checked)} />
          <span>Include bills already exported</span>
        </label>
        {backwards && (
          <p className="form-problem" role="alert">
            The start date is after the end date.
          </p>
        )}
        <div className="money-form-actions">
          <Button variant="primary" busy={busy === 'tally'} disabled={backwards || busy !== null} onClick={() => run('tally')}>
            <Download aria-hidden /> Tally XML
          </Button>
          <Button busy={busy === 'csv'} disabled={backwards || busy !== null} onClick={() => run('csv')}>
            <Download aria-hidden /> CSV for Marg or Excel
          </Button>
          <Button variant="ghost" busy={busy === 'masters'} disabled={busy !== null} onClick={() => run('masters')}>
            Shops and items for a new Tally company
          </Button>
        </div>
      </div>
      {status.data && (
        <dl className="money-export-last">
          {(['tally', 'csv'] as Target[]).map((target) => {
            const b = last(target)
            return (
              <div key={target}>
                <dt>Last {LABEL[target]} export</dt>
                <dd>
                  {b ? (
                    <>
                      {bills(b.invoice_count)}, {b.amount.display}, {when(b.created_at)}{' '}
                      <span className="mono muted">{b.batch_id}</span>
                    </>
                  ) : (
                    'None yet'
                  )}
                  {status.data.pending[target] > 0 && <span className="muted"> · {bills(status.data.pending[target])} waiting</span>}
                </dd>
              </div>
            )
          })}
        </dl>
      )}
      {voided.length > 0 && (
        <p className="form-problem money-export-voided" role="alert">
          {voided.length === 1 ? 'An exported bill was' : `${n(voided.length)} exported bills were`} cancelled later. Cancel{' '}
          {voided.length === 1 ? 'it' : 'them'} in your billing software too:{' '}
          {voided.map((v) => `${v.invoice_id} (${LABEL[v.target]})`).join(', ')}
        </p>
      )}
    </Panel>
  )
}
