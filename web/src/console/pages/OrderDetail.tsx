import clsx from 'clsx'
import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ChevronDown, Pencil, Plus, Trash2 } from 'lucide-react'
import { api, ApiError } from '../../lib/api'
import { INPUT_LABEL, LANGUAGE_LABEL, humanize, reason, rupees, stampFor, time, day, type StampKind } from '../../lib/format'
import { describe } from '../../lib/live'
import { useCustomer, useDecision, useFulfilment, useInbound, useOrder, useSkuNames } from '../../lib/queries'
import type { Order, OrderLine, ViewAction } from '../../lib/types'
import {
  Button,
  Confidence,
  ErrorNote,
  Loading,
  Meter,
  Panel,
  Reasons,
  Slip,
  Stamp,
  StatusTag,
  useToast,
} from '../../components/ui'
import { OrderJson } from '../../demo/OrderJson'
import './order-detail.css'

const UNITS = ['case', 'inner', 'piece', 'strip', 'dozen', 'gross', 'bag', 'kg']
const UNIT_WORD: Record<string, string> = { case: 'peti', inner: 'dabba', piece: 'pc', dozen: 'darjan' }

type LineEdit = { sku_id?: string; unit?: string; qty?: string; remove?: boolean }
type NewLine = { sku_id: string; unit: string; qty: string }

export default function OrderDetail() {
  const { id } = useParams()
  const order = useOrder(id)
  const inbound = useInbound()
  const skus = useSkuNames()
  const decide = useDecision()
  const fulfil = useFulfilment()
  const toast = useToast()
  const qc = useQueryClient()
  const [stamp, setStamp] = useState<StampKind | null>(null)
  const [editing, setEditing] = useState(false)
  const [edits, setEdits] = useState<Record<number, LineEdit>>({})
  const [added, setAdded] = useState<NewLine[]>([])
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [open, setOpen] = useState<number | null>(null)
  const [showJson, setShowJson] = useState(false)

  const d = order.data
  const customer = useCustomer(d?.order.customer_id)
  const versions = useQuery({
    queryKey: ['orders', 'versions', id],
    queryFn: () => api.get<{ versions: Order[] }>(`/api/v1/orders/${id}/versions`),
    enabled: !!id,
  })

  const sent = useMemo(
    () =>
      d?.order.source_message_ids
        .map((m) => inbound.data?.get(m))
        .filter((x): x is NonNullable<typeof x> => !!x) ?? [],
    [d, inbound.data],
  )

  if (order.isLoading) return <Loading />
  if (order.error || !d) return <ErrorNote error={order.error} retry={() => order.refetch()} />

  const { view, summary } = d
  const editable = ['awaiting_owner_approval', 'held', 'needs_clarification', 'awaiting_customer_confirmation'].includes(summary.status)
  const name = (sku: string | null) => (sku ? skus.data?.get(sku)?.name ?? sku : 'Not matched')

  async function act(a: ViewAction) {
    try {
      const res = await decide.mutateAsync({ orderId: summary.order_id, decision: a.route, version: summary.version, target: a.target })
      if (a.target === 'order') {
        const kind = stampFor(res.summary.status)
        setStamp(kind)
        toast(
          kind === 'held' ? 'Credit recheck failed. The order is on hold and was not booked.' : `${a.label}: done.`,
          kind === 'approved' ? 'patti' : kind === 'held' ? 'khata' : 'quiet',
        )
      } else {
        toast(`${a.label}: sent to the desk.`, 'quiet')
      }
      setTimeout(() => order.refetch(), 900)
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not send your decision', 'khata')
    }
  }

  const nextStep =
    summary.status === 'approved' ? ('dispatch' as const) : summary.status === 'dispatched' ? ('deliver' as const) : null

  async function advance(step: 'dispatch' | 'deliver') {
    try {
      await fulfil.mutateAsync({ orderId: summary.order_id, step, version: summary.version })
      toast(step === 'dispatch' ? `Order ${summary.order_id} dispatched. The shop is told.` : `Order ${summary.order_id} delivered.`, 'patti')
    } catch (e) {
      toast(
        e instanceof ApiError && e.status === 409
          ? 'This order changed since you opened it. Reload and try again.'
          : e instanceof Error
            ? e.message
            : 'Could not update the order',
        'khata',
      )
    }
  }

  async function saveEdits() {
    const changes = Object.entries(edits)
      .map(([no, e]) => ({
        line_no: Number(no),
        ...(e.remove ? { remove: true } : {}),
        ...(e.sku_id ? { sku_id: e.sku_id } : {}),
        ...(e.unit ? { unit: e.unit } : {}),
        ...(e.qty ? { qty: e.qty } : {}),
      }))
      .filter((c) => Object.keys(c).length > 1)
    const add = added.filter((a) => a.sku_id && Number(a.qty) > 0)
    if (!changes.length && !add.length) {
      setEditing(false)
      return
    }
    setSaving(true)
    try {
      await api.post(`/api/v1/orders/${summary.order_id}/edit`, { version: summary.version, changes, add, note: note || undefined })
      toast('Changes saved. The shop gets a fresh read-back to confirm.', 'patti')
      setEditing(false)
      setEdits({})
      setAdded([])
      setNote('')
      setTimeout(() => {
        qc.invalidateQueries({ queryKey: ['orders'] })
        qc.invalidateQueries({ queryKey: ['queue'] })
      }, 800)
    } catch (e) {
      toast(
        e instanceof ApiError && e.status === 409
          ? 'Someone changed this order while you were editing. Reload it and try again.'
          : e instanceof Error
            ? e.message
            : 'Could not save the changes',
        'khata',
      )
    } finally {
      setSaving(false)
    }
  }

  const ledger = customer.data?.ledger

  return (
    <div className="od">
      <Link to="/console/orders" className="back">
        <ArrowLeft aria-hidden /> All orders
      </Link>

      <header className="od-head">
        <div>
          <p className="od-id">{summary.order_id}</p>
          <h1>{summary.shop_name}</h1>
          <p className="od-sub">
            {summary.area}. {INPUT_LABEL[summary.input_kind] ?? summary.input_kind} in {LANGUAGE_LABEL[summary.language] ?? summary.language}, version{' '}
            {summary.version}, received {day(d.order.created_at)} at {time(d.order.created_at)}.
          </p>
        </div>
        <StatusTag status={summary.status} />
      </header>

      <div className="od-grid">
        <div className="stack">
          <section className="od-said" aria-label="What the shop sent">
            {sent.length ? (
              sent.map((m, i) => (
                <div className="bubble-in" key={i}>
                  <p>{m.text ?? `(${INPUT_LABEL[m.kind] ?? m.kind})`}</p>
                  <time>{time(m.at)}</time>
                </div>
              ))
            ) : (
              <div className="bubble-in">
                <p>{view.lines.map((l) => l.heard).join(', ')}</p>
              </div>
            )}
          </section>

          <Slip tone={summary.status === 'held' ? 'khata' : 'carbon'} className="od-slip">
            <div className="od-slip-head">
              <h2>What the desk understood</h2>
              {editable && !editing && (
                <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
                  <Pencil aria-hidden /> Edit lines
                </Button>
              )}
            </div>
            <div className="table-wrap">
              <table className="table od-lines">
                <thead>
                  <tr>
                    <th>Shop wrote</th>
                    <th>Product</th>
                    <th className="right">Qty</th>
                    <th className="right">Rate</th>
                    <th className="right">Amount</th>
                    <th>Match</th>
                    <th aria-label="Details" />
                  </tr>
                </thead>
                <tbody>
                  {d.order.lines.map((line, i) => {
                    const v = view.lines[i]
                    const e = edits[line.line_no] ?? {}
                    return (
                      <LineRow
                        key={line.line_no}
                        line={line}
                        rate={v?.unit_price ?? null}
                        per={v?.unit_price_per ?? null}
                        total={v?.total ?? null}
                        confidence={v?.confidence ?? null}
                        name={name}
                        editing={editing}
                        edit={e}
                        setEdit={(x) => setEdits((all) => ({ ...all, [line.line_no]: { ...e, ...x } }))}
                        open={open === line.line_no}
                        toggle={() => setOpen(open === line.line_no ? null : line.line_no)}
                        skuOptions={skus.data}
                      />
                    )
                  })}
                  {editing &&
                    added.map((a, i) => (
                      <tr key={`new-${i}`} className="is-new">
                        <td className="muted small">Added by you</td>
                        <td colSpan={2}>
                          <SkuPicker value={a.sku_id} options={skus.data} onChange={(sku) => setAdded((xs) => xs.map((x, j) => (j === i ? { ...x, sku_id: sku } : x)))} />
                        </td>
                        <td colSpan={2}>
                          <div className="od-qty">
                            <input className="input" inputMode="decimal" value={a.qty} onChange={(ev) => setAdded((xs) => xs.map((x, j) => (j === i ? { ...x, qty: ev.target.value } : x)))} aria-label="Quantity" />
                            <select className="input" value={a.unit} onChange={(ev) => setAdded((xs) => xs.map((x, j) => (j === i ? { ...x, unit: ev.target.value } : x)))} aria-label="Unit">
                              {UNITS.map((u) => (
                                <option key={u} value={u}>
                                  {humanize(u)}
                                </option>
                              ))}
                            </select>
                          </div>
                        </td>
                        <td colSpan={2}>
                          <Button size="sm" variant="ghost" onClick={() => setAdded((xs) => xs.filter((_, j) => j !== i))}>
                            Remove
                          </Button>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>

            {editing ? (
              <div className="od-editbar">
                <Button size="sm" variant="quiet" onClick={() => setAdded((xs) => [...xs, { sku_id: '', unit: 'case', qty: '1' }])}>
                  <Plus aria-hidden /> Add a line
                </Button>
                <input className="input" placeholder="Note for the record (optional)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} />
                <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setEdits({}); setAdded([]) }}>
                  Cancel
                </Button>
                <Button size="sm" variant="primary" busy={saving} onClick={saveEdits}>
                  Save and send read-back
                </Button>
              </div>
            ) : (
              <div className="od-total">
                <Reasons codes={summary.reason_codes} />
                <div>
                  <span>Subtotal before GST</span>
                  <strong className="num">{summary.subtotal.display}</strong>
                </div>
              </div>
            )}

            {stamp && (
              <div className="od-stamp">
                <Stamp kind={stamp} channel={summary.channel} />
              </div>
            )}
          </Slip>

          <details className="od-json" onToggle={(e) => setShowJson(e.currentTarget.open)}>
            <summary>Order record as JSON</summary>
            {showJson && <OrderJson orderId={summary.order_id} />}
          </details>

          {view.negotiation && (
            <Panel title="Price ask">
              <dl className="dl">
                <dt>Round</dt>
                <dd>{String(view.negotiation.round)}</dd>
                <dt>Shop asked</dt>
                <dd>
                  {String(view.negotiation.asked)} for {String(view.negotiation.qty)}
                </dd>
                <dt>List price</dt>
                <dd>{String(view.negotiation.reference)}</dd>
                <dt>Desk suggests</dt>
                <dd>{String(view.negotiation.recommendation)}</dd>
                <dt>Counter-offer</dt>
                <dd>{String(view.negotiation.counter)}</dd>
                <dt>Band</dt>
                <dd>{humanize(String(view.negotiation.band))}</dd>
              </dl>
              <div style={{ marginTop: 12 }}>
                <Reasons codes={(view.negotiation.reasons as string[]) ?? []} />
              </div>
            </Panel>
          )}
        </div>

        <aside className="stack od-side">
          {view.actions.length > 0 && (
            <Panel title="Your decision" className="od-decide">
              <p className="muted small">The shop has seen the read-back. Your tap sends the confirmation, or the refusal, {summary.channel === 'whatsapp' ? 'on WhatsApp' : 'in chat'}.</p>
              <div className="od-actions">
                {view.actions.map((a) => (
                  <Button
                    key={a.token}
                    size="lg"
                    variant={a.route === 'approve' ? 'approve' : 'quiet'}
                    onClick={() => act(a)}
                    busy={decide.isPending && decide.variables?.decision === a.route && decide.variables?.target === a.target}
                    disabled={!!stamp}
                  >
                    {a.label}
                  </Button>
                ))}
              </div>
            </Panel>
          )}

          {nextStep && (
            <Panel title="Fulfilment" className="od-decide">
              <p className="muted small">
                {nextStep === 'dispatch'
                  ? 'Booked and invoiced. Mark it dispatched when the goods leave, and the shop gets a note.'
                  : 'On its way. Mark it delivered once the shop has the goods.'}
              </p>
              <div className="od-actions">
                <Button size="lg" variant="primary" onClick={() => advance(nextStep)} busy={fulfil.isPending}>
                  {nextStep === 'dispatch' ? 'Mark dispatched' : 'Mark delivered'}
                </Button>
              </div>
            </Panel>
          )}

          <Panel title="Shop" aside={<Link to={`/console/shops/${summary.customer_id}`} className="od-link">Open khata</Link>}>
            {ledger ? (
              <div className="od-shop">
                <div>
                  <span className="muted small">Outstanding</span>
                  <strong className="figure-sm num">{ledger.outstanding.display}</strong>
                </div>
                <Meter
                  value={ledger.outstanding.paise ?? 0}
                  max={ledger.credit_limit.paise ?? 0}
                  tone={(ledger.overdue.paise ?? 0) > 0 ? 'khata' : 'carbon'}
                  label="Credit used"
                />
                <p className="small muted">
                  {ledger.headroom.display} left of {ledger.credit_limit.display} credit.{' '}
                  {(ledger.overdue.paise ?? 0) > 0 ? (
                    <span className="od-overdue">
                      {ledger.overdue.display} overdue by {ledger.oldest_overdue_days} days.
                    </span>
                  ) : (
                    'Nothing overdue.'
                  )}
                </p>
              </div>
            ) : (
              <Loading />
            )}
          </Panel>

          <Panel title="Trail">
            <ol className="trail">
              {d.audit.map((e) => (
                <li key={e.seq} className={clsx(e.event === 'outbound' && e.payload.released === false && 'is-bad')}>
                  <time>{time(e.at)}</time>
                  <div>
                    <strong>{describe(e)}</strong>
                    {e.event === 'outbound' && typeof e.payload.text === 'string' && <p className="trail-text">{e.payload.text}</p>}
                    {e.event === 'decision' && Array.isArray(e.payload.explanation) && <p className="trail-text">{(e.payload.explanation as string[]).join(' ')}</p>}
                  </div>
                </li>
              ))}
            </ol>
            <p className="small muted trail-foot">Each step is written to a hash-chained log, so no one can quietly change it later.</p>
          </Panel>

          {versions.data && versions.data.versions.length > 1 && (
            <Panel title="Versions">
              <ol className="versions">
                {versions.data.versions.map((v) => (
                  <li key={v.version}>
                    <span>v{v.version}</span>
                    <span>{humanize(v.status)}</span>
                    <span className="num">{rupees(v.subtotal_paise)}</span>
                  </li>
                ))}
              </ol>
            </Panel>
          )}
        </aside>
      </div>
    </div>
  )
}

function LineRow({
  line,
  rate,
  per,
  total,
  confidence,
  name,
  editing,
  edit,
  setEdit,
  open,
  toggle,
  skuOptions,
}: {
  line: OrderLine
  rate: string | null
  per: string | null
  total: string | null
  confidence: number | null
  name: (s: string | null) => string
  editing: boolean
  edit: LineEdit
  setEdit: (e: LineEdit) => void
  open: boolean
  toggle: () => void
  skuOptions: Map<string, { name: string }> | undefined
}) {
  const candidates = line.match?.candidates ?? []
  return (
    <>
      <tr className={clsx(line.status !== 'ok' && 'is-flagged', edit.remove && 'is-removed')}>
        <td className="od-heard">{line.draft.raw_text}</td>
        <td>
          {editing ? (
            <SkuPicker value={edit.sku_id ?? line.sku_id ?? ''} options={skuOptions} onChange={(sku) => setEdit({ sku_id: sku })} />
          ) : (
            <>
              <span className="od-product">{name(line.sku_id)}</span>
              {line.status !== 'ok' && (
                <span className="od-why">
                  {line.reason_codes
                    .filter((r) => !/list_price|matched_high/.test(r))
                    .map(reason)
                    .join(', ')}
                </span>
              )}
            </>
          )}
        </td>
        <td className="right num">
          {editing ? (
            <div className="od-qty">
              <input className="input" inputMode="decimal" defaultValue={line.qty_in_unit ?? ''} onChange={(e) => setEdit({ qty: e.target.value })} aria-label="Quantity" />
              <select className="input" defaultValue={line.unit ?? 'case'} onChange={(e) => setEdit({ unit: e.target.value })} aria-label="Unit">
                {UNITS.map((u) => (
                  <option key={u} value={u}>
                    {humanize(u)}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <>
              {line.qty_in_unit} {UNIT_WORD[line.unit ?? ''] ?? line.unit}
              {line.filled_pieces !== null && line.qty_pieces !== null && line.filled_pieces < line.qty_pieces && (
                <small className="od-part">
                  {line.filled_pieces} of {line.qty_pieces} pcs
                </small>
              )}
            </>
          )}
        </td>
        <td className="right num">
          {rate ?? '—'}
          {per && <small className="muted"> / {UNIT_WORD[per] ?? per}</small>}
        </td>
        <td className="right num od-amt">{total ?? '—'}</td>
        <td>
          <Confidence value={confidence} />
        </td>
        <td className="right">
          {editing ? (
            <button className="icon-btn" onClick={() => setEdit({ remove: !edit.remove })} aria-label={edit.remove ? 'Keep line' : 'Remove line'} aria-pressed={!!edit.remove}>
              <Trash2 />
            </button>
          ) : (
            candidates.length > 0 && (
              <button className={clsx('icon-btn', open && 'is-open')} onClick={toggle} aria-expanded={open} aria-label="Why this product">
                <ChevronDown />
              </button>
            )
          )}
        </td>
      </tr>
      {open && !editing && (
        <tr className="od-why-row">
          <td colSpan={7}>
            <p className="small muted">Products the desk weighed for “{line.draft.product_text}”, best first. Price basis: {humanize(line.quote?.basis ?? 'none')}.</p>
            <ol className="cands">
              {candidates.slice(0, 4).map((c) => (
                <li key={c.sku_id}>
                  <span>{name(c.sku_id)}</span>
                  <span className="cand-bar">
                    <i style={{ width: `${Math.max(2, c.score * 100)}%` }} />
                  </span>
                  <span className="num">{(c.score * 100).toFixed(1)}%</span>
                </li>
              ))}
            </ol>
          </td>
        </tr>
      )}
    </>
  )
}

function SkuPicker({ value, options, onChange }: { value: string; options: Map<string, { name: string }> | undefined; onChange: (sku: string) => void }) {
  const list = useMemo(() => [...(options?.entries() ?? [])].sort((a, b) => a[1].name.localeCompare(b[1].name)), [options])
  return (
    <select className="input od-sku" value={value} onChange={(e) => onChange(e.target.value)} aria-label="Product">
      <option value="">Choose a product</option>
      {list.map(([id, s]) => (
        <option key={id} value={id}>
          {s.name}
        </option>
      ))}
    </select>
  )
}
