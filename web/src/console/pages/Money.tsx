import { Fragment, useMemo, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, Plus, Printer, X } from 'lucide-react'
import { ApiError, api, qs } from '../../lib/api'
import type { Customer, Invoice, Money as MoneyValue } from '../../lib/types'
import { day, n, rupees, when } from '../../lib/format'
import { useCustomer, useMeta } from '../../lib/queries'
import {
  Button,
  Empty,
  ErrorNote,
  Field,
  Loading,
  PageHeader,
  Panel,
  Slip,
  Tabs,
  Tag,
  useToast,
} from '../../components/ui'
import { TallyExport } from './TallyExport'
import { PaymentFollowups } from './PaymentFollowups'
import './money.css'
import { ShopNote } from '../ShopBits'

type Tab = 'invoices' | 'payments' | 'claims' | 'followups'
type Mode = 'cash' | 'upi' | 'cheque' | 'neft'

interface TaxLineView {
  line_no: number
  sku_id: string
  description: string
  hsn: string
  unit: string
  quantity: number
  gst_bp: number
  unit_price: MoneyValue
  taxable: MoneyValue
  cgst: MoneyValue
  sgst: MoneyValue
  igst: MoneyValue
  total: MoneyValue
}

interface InvoiceDetail extends Invoice {
  distributor_state_code: string | null
  lines: TaxLineView[]
  taxable: MoneyValue | null
  cgst: MoneyValue | null
  sgst: MoneyValue | null
  igst: MoneyValue | null
}

interface PaymentRow {
  payment_id: string
  customer_id: string
  amount: MoneyValue
  mode: Mode
  reference: string | null
  received_on: string
  allocations: { invoice_id: string; amount: MoneyValue }[]
  unallocated: MoneyValue
}

interface Claim {
  claim_id: string
  message_id: string
  customer_id: string
  text: string
  received_at: string
  status: 'pending' | 'confirmed' | 'rejected'
  payment_id: string | null
  decided_at: string | null
  note: string | null
}

interface Receipt {
  amount_paise: number
  mode: Mode
  reference: string | null
  received_on: string
}

const MODE_LABEL: Record<Mode, string> = { cash: 'Cash', upi: 'UPI', cheque: 'Cheque', neft: 'Bank transfer (NEFT)' }

function toPaise(text: string): number | null {
  const clean = text.replace(/[₹,\s]/g, '')
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null
  return Math.round(Number(clean) * 100)
}

function localToday(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function daysBetween(from: string, to: string): number {
  return Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000)
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : 'the server did not answer'
}

function useShops() {
  const q = useQuery({
    queryKey: ['customers', 'list', {}],
    queryFn: () => api.get<{ total: number; items: Customer[] }>(`/api/v1/customers${qs({})}`),
  })
  const byId = useMemo(() => new Map((q.data?.items ?? []).map((c) => [c.customer_id, c])), [q.data])
  const sorted = useMemo(() => [...(q.data?.items ?? [])].sort((a, b) => a.shop_name.localeCompare(b.shop_name)), [q.data])
  return { byId, sorted }
}

function ShopCell({ id, shops }: { id: string; shops: Map<string, Customer> }) {
  const c = shops.get(id)
  return (
    <Link to={`/console/shops/${id}`} onClick={(e) => e.stopPropagation()}>
      {c?.shop_name ?? id}
    </Link>
  )
}

function useClaims() {
  return useQuery({
    queryKey: ['claims'],
    queryFn: () => api.get<{ items: Claim[] }>('/api/v1/payment-claims'),
  })
}

export default function Money() {
  const [params, setParams] = useSearchParams()
  const raw = params.get('tab')
  const tab: Tab = raw === 'payments' || raw === 'claims' || raw === 'followups' ? raw : 'invoices'
  const claims = useClaims()
  const pending = claims.data?.items.filter((c) => c.status === 'pending').length ?? 0

  const setTab = (t: Tab) => {
    const next = new URLSearchParams(params)
    next.set('tab', t)
    if (t !== 'payments') next.delete('shop')
    setParams(next, { replace: true })
  }

  return (
    <>
      <ShopNote />
      <PageHeader title="Money" lead="Bills you have issued, payments you have received, and payments shops say they have made.">
        <Tabs<Tab>
          value={tab}
          onChange={setTab}
          options={[
            { value: 'invoices', label: 'Invoices' },
            { value: 'payments', label: 'Payments' },
            {
              value: 'claims',
              label: (
                <>
                  Claims{pending > 0 && <span className="money-count">{pending}</span>}
                </>
              ),
            },
            { value: 'followups', label: 'Follow-ups' },
          ]}
        />
      </PageHeader>
      {tab === 'invoices' && <Invoices />}
      {tab === 'payments' && <Payments presetShop={params.get('shop') ?? ''} />}
      {tab === 'claims' && <Claims />}
      {tab === 'followups' && <PaymentFollowups />}
    </>
  )
}

/* Invoices ----------------------------------------------------------------------------- */

function Invoices() {
  const meta = useMeta()
  const { byId, sorted } = useShops()
  const [status, setStatus] = useState<'open' | 'paid' | 'all'>('open')
  const [shop, setShop] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const params = { status: status === 'all' ? undefined : status, customer_id: shop || undefined }
  const list = useQuery({
    queryKey: ['invoices', 'list', params],
    queryFn: () => api.get<{ items: Invoice[] }>(`/api/v1/invoices${qs(params)}`),
  })
  const today = meta.data?.business_date ?? localToday()

  const totals = useMemo(() => {
    let outstanding = 0
    let overdue = 0
    let late = 0
    for (const inv of list.data?.items ?? []) {
      const o = inv.outstanding.paise ?? 0
      outstanding += o
      if (inv.status === 'open' && o > 0 && inv.due_on < today) {
        overdue += o
        late += 1
      }
    }
    return { outstanding, overdue, late }
  }, [list.data, today])

  return (
    <>
      <TallyExport shops={sorted} />
      <div className="toolbar">
        <Tabs
          value={status}
          onChange={setStatus}
          options={[
            { value: 'open', label: 'Open' },
            { value: 'paid', label: 'Paid' },
            { value: 'all', label: 'All' },
          ]}
        />
        <label>
          <span className="sr-only">Shop</span>
          <select className="input" value={shop} onChange={(e) => setShop(e.target.value)}>
            <option value="">All shops</option>
            {sorted.map((c) => (
              <option key={c.customer_id} value={c.customer_id}>
                {c.shop_name}
              </option>
            ))}
          </select>
        </label>
      </div>

      {list.data && list.data.items.length > 0 && status !== 'paid' && (
        <dl className="money-sum">
          <div>
            <dt>Still to collect</dt>
            <dd className="figure-sm">{rupees(totals.outstanding)}</dd>
          </div>
          <div className={totals.overdue > 0 ? 'is-khata' : undefined}>
            <dt>Past due date</dt>
            <dd className="figure-sm">{rupees(totals.overdue)}</dd>
          </div>
          <div className={totals.late > 0 ? 'is-khata' : undefined}>
            <dt>Overdue bills</dt>
            <dd className="figure-sm">{n(totals.late)}</dd>
          </div>
        </dl>
      )}

      <Panel flush>
        {list.isPending ? (
          <div className="money-pad">
            <Loading label="Loading invoices" />
          </div>
        ) : list.isError ? (
          <div className="money-pad">
            <ErrorNote error={list.error} retry={() => list.refetch()} />
          </div>
        ) : list.data.items.length === 0 ? (
          status === 'open' ? (
            <Empty title="Nothing left to collect" action={<Button variant="ghost" onClick={() => setStatus('all')}>See all invoices</Button>}>
              Every bill{shop ? ' for this shop' : ''} is paid. New invoices appear here when you approve an order.
            </Empty>
          ) : (
            <Empty title="No invoices here">Invoices are raised when you approve an order.</Empty>
          )
        ) : (
          <div className="table-wrap">
            <table className="table money-table">
              <thead>
                <tr>
                  <th>Invoice</th>
                  <th>Shop</th>
                  <th>Issued</th>
                  <th>Due</th>
                  <th className="right">Total</th>
                  <th className="right">Paid</th>
                  <th className="right">Balance</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((inv) => {
                  const late = inv.status === 'open' && (inv.outstanding.paise ?? 0) > 0 ? daysBetween(inv.due_on, today) : 0
                  const expanded = open === inv.invoice_id
                  return (
                    <Fragment key={inv.invoice_id}>
                      <tr
                        className={late > 0 ? 'is-late money-row' : 'money-row'}
                        onClick={() => setOpen(expanded ? null : inv.invoice_id)}
                      >
                        <td>
                          <button
                            type="button"
                            className="money-expand"
                            aria-expanded={expanded}
                            aria-controls={`inv-${inv.invoice_id}`}
                            onClick={(e) => {
                              e.stopPropagation()
                              setOpen(expanded ? null : inv.invoice_id)
                            }}
                          >
                            {expanded ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
                            {inv.invoice_id}
                          </button>
                        </td>
                        <td>
                          <ShopCell id={inv.customer_id} shops={byId} />
                        </td>
                        <td>{day(inv.issued_on)}</td>
                        <td>
                          {day(inv.due_on)}
                          {late > 0 && <div className="money-late">{late} days overdue</div>}
                        </td>
                        <td className="right">{inv.total.display}</td>
                        <td className="right">{inv.paid.display}</td>
                        <td className="right">
                          {inv.status === 'paid' ? <Tag tone="patti">Paid</Tag> : <strong className="money-amt">{inv.outstanding.display}</strong>}
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="money-detail-row" id={`inv-${inv.invoice_id}`}>
                          <td colSpan={7}>
                            <InvoiceBreakdown id={inv.invoice_id} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </>
  )
}

function InvoiceBreakdown({ id }: { id: string }) {
  const q = useQuery({
    queryKey: ['invoices', 'detail', id],
    queryFn: () => api.get<InvoiceDetail>(`/api/v1/invoices/${id}`),
  })
  if (q.isPending) return <Loading label="Loading GST breakdown" />
  if (q.isError) return <ErrorNote error={q.error} retry={() => q.refetch()} />
  const inv = q.data
  if (inv.lines.length === 0) {
    return (
      <p className="money-note">
        Opening balance carried over from your old khata. It has no item lines or GST split.
      </p>
    )
  }
  const interstate = (inv.igst?.paise ?? 0) > 0
  return (
    <div className="money-bill">
      <div className="money-bill-head">
        <span>
          {inv.order_id && (
            <>
              From order <Link to={`/console/orders/${inv.order_id}`}>{inv.order_id}</Link>.{' '}
            </>
          )}
          {interstate ? 'Shop is in another state: IGST.' : 'Same state: CGST and SGST.'}
        </span>
        {inv.gst_state_code && <span className="muted">Place of supply {inv.gst_state_code}</span>}
        <PrintInvoice inv={inv} />
      </div>
      <div className="table-wrap">
        <table className="table money-gst">
          <thead>
            <tr>
              <th>#</th>
              <th>Item</th>
              <th>HSN</th>
              <th className="right">Qty</th>
              <th className="right">Rate</th>
              <th className="right">Taxable</th>
              <th className="right">GST</th>
              {interstate ? (
                <th className="right">IGST</th>
              ) : (
                <>
                  <th className="right">CGST</th>
                  <th className="right">SGST</th>
                </>
              )}
              <th className="right">Total</th>
            </tr>
          </thead>
          <tbody>
            {inv.lines.map((l) => (
              <tr key={l.line_no}>
                <td>{l.line_no}</td>
                <td>{l.description}</td>
                <td>{l.hsn}</td>
                <td className="right">
                  {n(l.quantity)} {l.unit}
                </td>
                <td className="right">{l.unit_price.display}</td>
                <td className="right">{l.taxable.display}</td>
                <td className="right">{l.gst_bp / 100}%</td>
                {interstate ? (
                  <td className="right">{l.igst.display}</td>
                ) : (
                  <>
                    <td className="right">{l.cgst.display}</td>
                    <td className="right">{l.sgst.display}</td>
                  </>
                )}
                <td className="right">{l.total.display}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={5}>Total</td>
              <td className="right">{inv.taxable?.display}</td>
              <td />
              {interstate ? (
                <td className="right">{inv.igst?.display}</td>
              ) : (
                <>
                  <td className="right">{inv.cgst?.display}</td>
                  <td className="right">{inv.sgst?.display}</td>
                </>
              )}
              <td className="right">{inv.total.display}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  )
}

const fullDate = (iso: string) =>
  new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })

/** A print-ready tax invoice: the browser's Print dialog also saves it as PDF. */
function PrintInvoice({ inv }: { inv: InvoiceDetail }) {
  const meta = useMeta()
  const shop = useCustomer(inv.customer_id)
  const [on, setOn] = useState(false)
  const interstate = (inv.igst?.paise ?? 0) > 0
  const c = shop.data?.customer

  function print() {
    setOn(true)
    // Let the sheet render, then print only it.
    requestAnimationFrame(() => {
      document.body.classList.add('printing-invoice')
      const done = () => {
        document.body.classList.remove('printing-invoice')
        setOn(false)
        window.removeEventListener('afterprint', done)
      }
      window.addEventListener('afterprint', done)
      window.print()
    })
  }

  return (
    <>
      <Button size="sm" variant="quiet" onClick={print}>
        <Printer aria-hidden /> Print or save PDF
      </Button>
      {on && (
        <article className="print-sheet" aria-hidden>
          <header className="ps-head">
            <div>
              <h1>Tax invoice</h1>
              <p>{meta.data?.distributor ?? 'Distributor'}</p>
              {inv.distributor_state_code && <p>State code {inv.distributor_state_code}</p>}
            </div>
            <dl>
              <dt>Invoice</dt>
              <dd>{inv.invoice_id}</dd>
              <dt>Issued</dt>
              <dd>{fullDate(inv.issued_on)}</dd>
              <dt>Due</dt>
              <dd>{fullDate(inv.due_on)}</dd>
              {inv.order_id && (
                <>
                  <dt>Order</dt>
                  <dd>{inv.order_id}</dd>
                </>
              )}
            </dl>
          </header>
          <section className="ps-to">
            <span>Bill to</span>
            <strong>{c?.shop_name ?? inv.customer_id}</strong>
            {c && <span>{c.area}</span>}
            {inv.gst_state_code && <span>Place of supply {inv.gst_state_code}</span>}
          </section>
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Item</th>
                <th>HSN</th>
                <th>Qty</th>
                <th>Rate</th>
                <th>Taxable</th>
                <th>GST</th>
                {interstate ? <th>IGST</th> : (
                  <>
                    <th>CGST</th>
                    <th>SGST</th>
                  </>
                )}
                <th>Total</th>
              </tr>
            </thead>
            <tbody>
              {inv.lines.map((l) => (
                <tr key={l.line_no}>
                  <td>{l.line_no}</td>
                  <td>{l.description}</td>
                  <td>{l.hsn}</td>
                  <td>
                    {n(l.quantity)} {l.unit}
                  </td>
                  <td>{l.unit_price.display}</td>
                  <td>{l.taxable.display}</td>
                  <td>{l.gst_bp / 100}%</td>
                  {interstate ? <td>{l.igst.display}</td> : (
                    <>
                      <td>{l.cgst.display}</td>
                      <td>{l.sgst.display}</td>
                    </>
                  )}
                  <td>{l.total.display}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <dl className="ps-sum">
            <dt>Taxable value</dt>
            <dd>{inv.taxable?.display}</dd>
            {interstate ? (
              <>
                <dt>IGST</dt>
                <dd>{inv.igst?.display}</dd>
              </>
            ) : (
              <>
                <dt>CGST</dt>
                <dd>{inv.cgst?.display}</dd>
                <dt>SGST</dt>
                <dd>{inv.sgst?.display}</dd>
              </>
            )}
            <dt className="ps-total">Invoice total</dt>
            <dd className="ps-total">{inv.total.display}</dd>
            {(inv.paid.paise ?? 0) > 0 && (
              <>
                <dt>Paid</dt>
                <dd>{inv.paid.display}</dd>
                <dt>Balance due</dt>
                <dd>{inv.outstanding.display}</dd>
              </>
            )}
          </dl>
          {meta.data && /synthetic/i.test(meta.data.distributor) && <p className="ps-note">Synthetic demo data. Not a real tax invoice.</p>}
        </article>
      )}
    </>
  )
}

/* Payments ----------------------------------------------------------------------------- */

function Payments({ presetShop }: { presetShop: string }) {
  const { byId, sorted } = useShops()
  const list = useQuery({
    queryKey: ['payments', 'list'],
    queryFn: () => api.get<{ items: PaymentRow[] }>('/api/v1/payments'),
  })
  const [formOpen, setFormOpen] = useState(!!presetShop)
  const showForm = formOpen || (list.data?.items.length === 0 && !list.isPending)
  const rows = useMemo(
    () => [...(list.data?.items ?? [])].sort((a, b) => b.received_on.localeCompare(a.received_on)),
    [list.data],
  )

  return (
    <div className="stack">
      {showForm ? (
        <RecordPayment shops={sorted} preset={presetShop} onClose={list.data?.items.length ? () => setFormOpen(false) : undefined} />
      ) : (
        <div>
          <Button variant="primary" onClick={() => setFormOpen(true)}>
            <Plus aria-hidden />
            Record payment
          </Button>
        </div>
      )}
      <Panel flush title="Payments received" aside={rows.length > 0 && <span className="small muted">{n(rows.length)} receipts</span>}>
        {list.isPending ? (
          <div className="money-pad">
            <Loading label="Loading payments" />
          </div>
        ) : list.isError ? (
          <div className="money-pad">
            <ErrorNote error={list.error} retry={() => list.refetch()} />
          </div>
        ) : rows.length === 0 ? (
          <Empty title="No payments recorded yet">
            When a shop pays you in cash, UPI, cheque or bank transfer, record it above. It is put against their oldest bill first.
          </Empty>
        ) : (
          <div className="table-wrap">
            <table className="table money-table">
              <thead>
                <tr>
                  <th>Received</th>
                  <th>Shop</th>
                  <th className="right">Amount</th>
                  <th>Mode</th>
                  <th>Reference</th>
                  <th>Put against</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.payment_id}>
                    <td>{day(p.received_on)}</td>
                    <td>
                      <ShopCell id={p.customer_id} shops={byId} />
                    </td>
                    <td className="right">
                      <strong className="money-amt">{p.amount.display}</strong>
                    </td>
                    <td>{MODE_LABEL[p.mode] ?? p.mode}</td>
                    <td>{p.reference ?? <span className="muted">None</span>}</td>
                    <td>
                      <ul className="money-alloc">
                        {p.allocations.map((a) => (
                          <li key={a.invoice_id}>
                            {a.invoice_id} <span className="muted">{a.amount.display}</span>
                          </li>
                        ))}
                        {(p.unallocated.paise ?? 0) > 0 && (
                          <li>
                            <Tag tone="haldi">{p.unallocated.display} advance</Tag>
                          </li>
                        )}
                      </ul>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}

function ReceiptFields({
  value,
  onChange,
  children,
}: {
  value: { amount: string; mode: Mode; reference: string; received_on: string }
  onChange: (v: Partial<{ amount: string; mode: Mode; reference: string; received_on: string }>) => void
  children?: ReactNode
}) {
  return (
    <>
      {children}
      <Field label="Amount (₹)">
        <input required inputMode="decimal" value={value.amount} onChange={(e) => onChange({ amount: e.target.value })} placeholder="12500" />
      </Field>
      <Field label="Mode">
        <select value={value.mode} onChange={(e) => onChange({ mode: e.target.value as Mode })}>
          {(Object.keys(MODE_LABEL) as Mode[]).map((m) => (
            <option key={m} value={m}>
              {MODE_LABEL[m]}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Reference" hint={value.mode === 'cash' ? 'Optional for cash' : 'UTR, cheque number or receipt number'}>
        <input maxLength={128} value={value.reference} onChange={(e) => onChange({ reference: e.target.value })} />
      </Field>
      <Field label="Received on">
        <input required type="date" value={value.received_on} onChange={(e) => onChange({ received_on: e.target.value })} />
      </Field>
    </>
  )
}

function readReceipt(v: { amount: string; mode: Mode; reference: string; received_on: string }): Receipt | string {
  const paise = toPaise(v.amount)
  if (paise === null || paise <= 0) return 'Write the amount in rupees, like 12500 or 12500.50.'
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v.received_on)) return 'Pick the date the money came in.'
  return { amount_paise: paise, mode: v.mode, reference: v.reference.trim() || null, received_on: v.received_on }
}

function conflictText(err: unknown): string {
  if (err instanceof ApiError && err.status === 409) {
    return `Not recorded: ${err.message}. A payment with this reference is already in your list for this shop and mode. If this is a different payment, use its own reference.`
  }
  if (err instanceof ApiError && err.status === 404) return 'Not recorded: the server does not know this shop. Pick it again from the list.'
  return `Not recorded: ${message(err)}. Nothing was saved, so you can try again.`
}

function RecordPayment({ shops, preset, onClose }: { shops: Customer[]; preset: string; onClose?: () => void }) {
  const qc = useQueryClient()
  const toast = useToast()
  const meta = useMeta()
  const [shop, setShop] = useState(preset)
  const [v, setV] = useState({ amount: '', mode: 'upi' as Mode, reference: '', received_on: '' })
  const [error, setError] = useState<string | null>(null)
  const date = v.received_on || meta.data?.business_date || localToday()
  const selected = shops.find((c) => c.customer_id === shop)

  const record = useMutation({
    mutationFn: (body: Receipt & { customer_id: string }) => api.post<PaymentRow>('/api/v1/payments', body),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ['payments'] })
      qc.invalidateQueries({ queryKey: ['invoices'] })
      qc.invalidateQueries({ queryKey: ['customers'] })
      const against = p.allocations.map((a) => a.invoice_id).join(', ')
      toast(
        `Recorded ${p.amount.display} from ${selected?.shop_name ?? p.customer_id}${against ? `, put against ${against}` : ''}.`,
        'patti',
      )
      setV({ amount: '', mode: v.mode, reference: '', received_on: v.received_on })
      setError(null)
    },
    onError: (err) => setError(conflictText(err)),
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    if (!shop) return setError('Pick the shop that paid.')
    const r = readReceipt({ ...v, received_on: date })
    if (typeof r === 'string') return setError(r)
    record.mutate({ ...r, customer_id: shop })
  }

  return (
    <Panel
      title="Record payment"
      className="money-form-panel"
      aside={
        onClose && (
          <Button size="sm" variant="ghost" onClick={onClose} aria-label="Close the payment form">
            <X aria-hidden />
          </Button>
        )
      }
    >
      <form className="money-form" onSubmit={submit}>
        <ReceiptFields value={{ ...v, received_on: date }} onChange={(p) => setV((x) => ({ ...x, ...p }))}>
          <Field
            label="Shop"
            hint={selected?.outstanding ? `Owes ${selected.outstanding.display}${(selected.overdue?.paise ?? 0) > 0 ? `, ${selected.overdue?.display} overdue` : ''}` : undefined}
          >
            <select required value={shop} onChange={(e) => setShop(e.target.value)}>
              <option value="">Pick a shop</option>
              {shops.map((c) => (
                <option key={c.customer_id} value={c.customer_id}>
                  {c.shop_name}, {c.area}
                </option>
              ))}
            </select>
          </Field>
        </ReceiptFields>
        {error && (
          <p className="form-problem" role="alert">
            {error}
          </p>
        )}
        <div className="money-form-actions">
          <Button type="submit" variant="primary" busy={record.isPending}>
            Record payment
          </Button>
          <span className="small muted">It is put against the oldest open bill first.</span>
        </div>
      </form>
    </Panel>
  )
}

/* Claims ------------------------------------------------------------------------------- */

function guessAmount(text: string): string {
  const tagged = text.match(/(?:₹|rs\.?|inr|rupees?)\s*([\d,]+(?:\.\d{1,2})?)/i) ?? text.match(/([\d,]+(?:\.\d{1,2})?)\s*(?:rs|rupees?|\/-)/i)
  return tagged ? tagged[1].replace(/,/g, '') : ''
}

function guessMode(text: string): Mode {
  if (/neft|imps|rtgs|bank transfer/i.test(text)) return 'neft'
  if (/cheque|check|chq/i.test(text)) return 'cheque'
  if (/cash|nakad|नकद/i.test(text)) return 'cash'
  return 'upi'
}

function Claims() {
  const { byId } = useShops()
  const claims = useClaims()
  if (claims.isPending) return <Loading label="Loading claims" />
  if (claims.isError) return <ErrorNote error={claims.error} retry={() => claims.refetch()} />
  const items = [...claims.data.items].sort((a, b) => b.received_at.localeCompare(a.received_at))
  const pending = items.filter((c) => c.status === 'pending')
  const done = items.filter((c) => c.status !== 'pending')

  if (items.length === 0) {
    return (
      <Panel>
        <Empty title="No payment claims" action={<Link to="/console/money?tab=payments">Record a payment yourself</Link>}>
          When a shop writes "payment kar diya" on WhatsApp, the message lands here for you to check against your bank or cash
          book before it counts.
        </Empty>
      </Panel>
    )
  }

  return (
    <div className="stack">
      <section aria-labelledby="claims-waiting">
        <h2 id="claims-waiting" className="money-h2">
          Waiting for you to check {pending.length > 0 && <span className="muted">{pending.length}</span>}
        </h2>
        {pending.length === 0 ? (
          <p className="muted">Nothing to check. Every claim has been confirmed or rejected.</p>
        ) : (
          <div className="money-claims">
            {pending.map((c) => (
              <PendingClaim key={c.claim_id} claim={c} shop={byId.get(c.customer_id)} />
            ))}
          </div>
        )}
      </section>
      {done.length > 0 && (
        <Panel flush title="Checked claims">
          <div className="table-wrap">
            <table className="table money-table">
              <thead>
                <tr>
                  <th>Shop</th>
                  <th>They wrote</th>
                  <th>Outcome</th>
                  <th>Decided</th>
                </tr>
              </thead>
              <tbody>
                {done.map((c) => (
                  <tr key={c.claim_id}>
                    <td>
                      <ShopCell id={c.customer_id} shops={byId} />
                    </td>
                    <td className="money-quote-cell">
                      <q className="money-quote">{c.text}</q>
                    </td>
                    <td>
                      {c.status === 'confirmed' ? <Tag tone="patti">Confirmed</Tag> : <Tag tone="khata">Rejected</Tag>}
                      {c.note && <div className="small muted">{c.note}</div>}
                    </td>
                    <td>{c.decided_at ? when(c.decided_at) : <span className="muted">Unknown</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  )
}

function PendingClaim({ claim, shop }: { claim: Claim; shop?: Customer }) {
  const qc = useQueryClient()
  const toast = useToast()
  const [step, setStep] = useState<'idle' | 'confirm' | 'reject'>('idle')
  const [v, setV] = useState(() => ({
    amount: guessAmount(claim.text),
    mode: guessMode(claim.text),
    reference: '',
    received_on: claim.received_at.slice(0, 10),
  }))
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const name = shop?.shop_name ?? claim.customer_id

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['claims'] })
    qc.invalidateQueries({ queryKey: ['payments'] })
    qc.invalidateQueries({ queryKey: ['invoices'] })
    qc.invalidateQueries({ queryKey: ['customers'] })
  }
  const confirm = useMutation({
    mutationFn: (r: Receipt) => api.post<Claim>(`/api/v1/payment-claims/${claim.claim_id}/confirm`, r),
    onSuccess: (_c, r) => {
      refresh()
      toast(`Confirmed ${rupees(r.amount_paise)} from ${name}. It is in their khata now.`, 'patti')
    },
    onError: (err) =>
      setError(
        err instanceof ApiError && err.status === 409
          ? `Not confirmed: ${err.message}. It may already be decided, or this reference is already recorded. Refresh the list to check.`
          : `Not confirmed: ${message(err)}.`,
      ),
  })
  const reject = useMutation({
    mutationFn: () => api.post<Claim>(`/api/v1/payment-claims/${claim.claim_id}/reject`, { note: note.trim() || null }),
    onSuccess: () => {
      refresh()
      toast(`Rejected the claim from ${name}. Nothing was posted to their khata.`)
    },
    onError: (err) => setError(`Not rejected: ${message(err)}.`),
  })

  function submitConfirm(e: FormEvent) {
    e.preventDefault()
    setError(null)
    const r = readReceipt(v)
    if (typeof r === 'string') return setError(r)
    confirm.mutate(r)
  }

  return (
    <Slip tone="haldi" className="money-claim">
      <div className="money-claim-head">
        <Link to={`/console/shops/${claim.customer_id}`}>{name}</Link>
        <span className="small muted">{when(claim.received_at)}</span>
      </div>
      <blockquote className="money-claim-text">{claim.text}</blockquote>
      {shop?.outstanding && (
        <p className="small muted">
          They owe {shop.outstanding.display}
          {(shop.overdue?.paise ?? 0) > 0 && <>, of which {shop.overdue?.display} is overdue</>}.
        </p>
      )}

      {step === 'idle' && (
        <div className="money-claim-actions">
          <Button variant="approve" size="sm" onClick={() => setStep('confirm')}>
            Confirm payment
          </Button>
          <Button variant="quiet" size="sm" onClick={() => setStep('reject')}>
            Reject
          </Button>
        </div>
      )}

      {step === 'confirm' && (
        <form className="money-form money-form-tight" onSubmit={submitConfirm}>
          <p className="small money-form-note">
            Check your bank or cash book first. Fill in what actually came in; it is posted to their khata.
          </p>
          <ReceiptFields value={v} onChange={(p) => setV((x) => ({ ...x, ...p }))} />
          {error && (
            <p className="form-problem" role="alert">
              {error}
            </p>
          )}
          <div className="money-form-actions">
            <Button type="submit" variant="approve" size="sm" busy={confirm.isPending}>
              Confirm and post
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setStep('idle')}>
              Back
            </Button>
          </div>
        </form>
      )}

      {step === 'reject' && (
        <form
          className="money-form money-form-tight"
          onSubmit={(e) => {
            e.preventDefault()
            setError(null)
            reject.mutate()
          }}
        >
          <Field label="Note for your records" hint="Optional, for example: no UPI credit on this date">
            <textarea rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} autoFocus />
          </Field>
          {error && (
            <p className="form-problem" role="alert">
              {error}
            </p>
          )}
          <div className="money-form-actions">
            <Button type="submit" variant="danger" size="sm" busy={reject.isPending}>
              Reject claim
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setStep('idle')}>
              Back
            </Button>
          </div>
        </form>
      )}
    </Slip>
  )
}
