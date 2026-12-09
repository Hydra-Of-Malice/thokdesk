import clsx from 'clsx'
import { useEffect, useId, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { Button, Empty, ErrorNote, Field, Loading, PageHeader, Panel, Slip, Tabs, Tag, useToast } from '../../components/ui'
import { api } from '../../lib/api'
import type { Tone } from '../../lib/format'
import { day, humanize, n, rupees, when } from '../../lib/format'
import type { AuditEntry, Money, Sku } from '../../lib/types'
import { SkuSearch } from './Stock'
import './replenishment.css'
import { ShopNote } from '../ShopBits'

// Shapes ---------------------------------------------------------------------------------
// The server renames every *_paise field to a Money object without the suffix.

type POStatus = 'draft' | 'awaiting_approval' | 'approved' | 'rejected'

interface Finding {
  code: string
  action: 'note' | 'hold_line' | 'hold_excess'
  reason_en: string
  reason_hi: string
  question_en: string | null
  question_hi: string | null
}

interface POLine {
  sku_id: string
  sku_name: string
  abc_class: string
  cases: number
  case_pack: number
  pieces: number
  price_per_case: Money
  line_total: Money
  reason_codes: string[]
  reason_en: string
  reason_hi: string
  confidence: { level: 'high' | 'medium' | 'low'; score: number; basis: string }
  findings: Finding[]
}

interface HeldLine {
  sku_id: string
  sku_name: string
  requested_by: string
  requested_cases: number
  allowed_cases: number
  held_cases: number
  reason_codes: string[]
  reason_en: string
  reason_hi: string
}

interface Question {
  sku_id: string | null
  code: string
  question_en: string
  question_hi: string
}

interface Draft {
  po_draft_id: string
  supplier_id: string
  created_on: string
  status: POStatus
  trigger_order_id: string | null
  lines: POLine[]
  held_lines: HeldLine[]
  questions: Question[]
  total_cases: number
  total: Money
  budget: Money | null
  deferred: Money
  reason_codes: string[]
  findings: Finding[]
  summary_en: string
  summary_hi: string
  decided_by: string | null
  decided_at: string | null
  decision_note: string | null
  received_at: string | null
}

interface DraftDetail extends Draft {
  audit: AuditEntry[]
}

interface DraftList {
  items: Draft[]
  total: number
}

type Stage = 'waiting' | 'empty' | 'approved' | 'received' | 'rejected'

function stage(d: Draft): Stage {
  if (d.status === 'approved') return d.received_at ? 'received' : 'approved'
  if (d.status === 'awaiting_approval') return 'waiting'
  if (d.status === 'draft') return 'empty'
  return 'rejected'
}

const STAGE: Record<Stage, { label: string; tone: Tone }> = {
  waiting: { label: 'Needs your approval', tone: 'carbon' },
  empty: { label: 'Nothing to order', tone: 'haldi' },
  approved: { label: 'Approved, not received', tone: 'patti' },
  received: { label: 'Received in godown', tone: 'patti' },
  rejected: { label: 'Rejected', tone: 'quiet' },
}

const CONFIDENCE_TONE: Record<string, Tone> = { high: 'patti', medium: 'haldi', low: 'khata' }

const AUDIT_TEXT: Record<string, string> = {
  replenishment_created: 'Draft made',
  replenishment_approved: 'You approved',
  replenishment_rejected: 'You rejected',
  replenishment_received: 'Received into stock',
}

function slipNo(id: string): string {
  return id.replace(/^PO-/, '').slice(0, 6).toUpperCase()
}

function plural(count: number, one: string, many = `${one}s`) {
  return `${n(count)} ${count === 1 ? one : many}`
}

type Filter = 'all' | 'waiting' | 'approved' | 'done'

// Page -----------------------------------------------------------------------------------

export default function Replenishment() {
  const [creating, setCreating] = useState(false)
  const [filter, setFilter] = useState<Filter>('all')
  const [open, setOpen] = useState<string | null>(null)
  const drafts = useQuery({
    queryKey: ['drafts', 'list'],
    queryFn: () => api.get<DraftList>('/api/v1/replenishment/drafts?limit=200'),
  })
  const all = useMemo(() => drafts.data?.items ?? [], [drafts.data])
  const suppliers = useMemo(() => [...new Set(all.map((d) => d.supplier_id))].sort(), [all])
  const shown = all.filter((d) => {
    const s = stage(d)
    if (filter === 'waiting') return s === 'waiting'
    if (filter === 'approved') return s === 'approved'
    if (filter === 'done') return s === 'received' || s === 'rejected' || s === 'empty'
    return true
  })
  const waiting = all.filter((d) => stage(d) === 'waiting').length
  const toReceive = all.filter((d) => stage(d) === 'approved').length

  return (
    <div className="rs-page">
      <ShopNote />
      <PageHeader
        title="Restock"
        lead="Drafts purchase orders to your suppliers from what shops have been buying and what is left in the godown. Nothing goes to a supplier until you approve it."
      >
        {!creating && (
          <Button variant="primary" onClick={() => setCreating(true)}>
            <Plus aria-hidden /> New draft
          </Button>
        )}
      </PageHeader>

      {creating && (
        <NewDraft
          suppliers={suppliers}
          onCancel={() => setCreating(false)}
          onCreated={(d) => {
            setCreating(false)
            setFilter('all')
            setOpen(d.po_draft_id)
          }}
        />
      )}

      <div className="toolbar rs-toolbar">
        <Tabs
          value={filter}
          onChange={setFilter}
          options={[
            { value: 'all', label: `All ${all.length ? n(all.length) : ''}`.trim() },
            { value: 'waiting', label: `To approve${waiting ? ` ${n(waiting)}` : ''}` },
            { value: 'approved', label: `To receive${toReceive ? ` ${n(toReceive)}` : ''}` },
            { value: 'done', label: 'Closed' },
          ]}
        />
      </div>

      {drafts.isError ? (
        <ErrorNote error={drafts.error} retry={() => drafts.refetch()} />
      ) : drafts.isLoading ? (
        <Loading label="Opening the order book" />
      ) : shown.length === 0 ? (
        <Panel>
          <Empty
            title={all.length ? 'Nothing in this list' : 'No purchase orders yet'}
            action={
              !all.length && !creating ? (
                <Button variant="primary" onClick={() => setCreating(true)}>
                  Make the first draft
                </Button>
              ) : undefined
            }
          >
            {all.length
              ? 'Pick another list above.'
              : 'Give a supplier’s terms for the products you buy from them, and the desk works out how many cases to order.'}
          </Empty>
        </Panel>
      ) : (
        <div className="rs-slips">
          {shown.map((d) => (
            <DraftSlip
              key={d.po_draft_id}
              draft={d}
              open={open === d.po_draft_id}
              onToggle={() => setOpen((o) => (o === d.po_draft_id ? null : d.po_draft_id))}
            />
          ))}
        </div>
      )}
    </div>
  )
}

// One purchase order slip ----------------------------------------------------------------

function DraftSlip({ draft, open, onToggle }: { draft: Draft; open: boolean; onToggle: () => void }) {
  const toast = useToast()
  const qc = useQueryClient()
  const s = stage(draft)
  const detailId = useId()
  const [note, setNote] = useState('')
  const [noting, setNoting] = useState(false)
  const [confirm, setConfirm] = useState<'reject' | 'receive' | null>(null)

  useEffect(() => {
    if (!confirm) return
    const t = window.setTimeout(() => setConfirm(null), 5000)
    return () => window.clearTimeout(t)
  }, [confirm])

  const act = useMutation({
    mutationFn: (kind: 'approve' | 'reject' | 'receive') =>
      kind === 'receive'
        ? api.post<Draft>(`/api/v1/replenishment/drafts/${encodeURIComponent(draft.po_draft_id)}/receive`)
        : api.post<Draft>(
            `/api/v1/replenishment/drafts/${encodeURIComponent(draft.po_draft_id)}/${kind}`,
            note.trim() ? { note: note.trim() } : {},
          ),
    onSuccess: (_d, kind) => {
      const no = slipNo(draft.po_draft_id)
      if (kind === 'approve') toast(`Purchase order No. ${no} approved. Send it to ${draft.supplier_id} when ready.`, 'patti')
      if (kind === 'reject') toast(`Purchase order No. ${no} rejected.`, 'quiet')
      if (kind === 'receive') toast(`${plural(draft.total_cases, 'case')} from No. ${no} added to stock.`, 'patti')
      setConfirm(null)
      setNote('')
      setNoting(false)
      qc.invalidateQueries({ queryKey: ['drafts'] })
      if (kind === 'receive') {
        qc.invalidateQueries({ queryKey: ['catalogue'] })
        qc.invalidateQueries({ queryKey: ['stock'] })
      }
    },
    onError: (e) => toast(e instanceof Error ? e.message : 'That did not go through.', 'khata'),
  })

  const busy = act.isPending ? act.variables : undefined
  const canDecide = s === 'waiting' || s === 'empty'

  return (
    <Slip tone={STAGE[s].tone === 'carbon' ? undefined : STAGE[s].tone} className={clsx('rs-slip', `is-${s}`)}>
      <div className="rs-slip-head">
        <div className="rs-slip-who">
          <h2>{draft.supplier_id}</h2>
          <span className="small muted">
            Purchase order, drafted {day(draft.created_on)}
            {draft.decided_at && s !== 'waiting' && `, decided ${when(draft.decided_at)}`}
            {draft.received_at && `, received ${when(draft.received_at)}`}
          </span>
        </div>
        <div className="rs-aside">
          <span className="rs-no">No. {slipNo(draft.po_draft_id)}</span>
          <span className={clsx('status', `tone-${STAGE[s].tone}`)}>
            <i aria-hidden />
            {STAGE[s].label}
          </span>
        </div>
      </div>

      <dl className="rs-figures">
        <div>
          <dt>Lines</dt>
          <dd>{n(draft.lines.length)}</dd>
        </div>
        <div>
          <dt>Cases</dt>
          <dd>{n(draft.total_cases)}</dd>
        </div>
        <div className="rs-figure-total">
          <dt>Value</dt>
          <dd>{draft.total.display ?? rupees(draft.total.paise)}</dd>
        </div>
        {draft.budget?.paise != null && (
          <div>
            <dt>Cash budget</dt>
            <dd>{draft.budget.display}</dd>
          </div>
        )}
        {(draft.held_lines.length > 0 || (draft.deferred.paise ?? 0) > 0) && (
          <div className="rs-figure-held">
            <dt>Held back</dt>
            <dd>
              {draft.held_lines.length > 0 && plural(draft.held_lines.length, 'line')}
              {draft.held_lines.length > 0 && (draft.deferred.paise ?? 0) > 0 && ', '}
              {(draft.deferred.paise ?? 0) > 0 && `${draft.deferred.display} deferred`}
            </dd>
          </div>
        )}
      </dl>

      {draft.questions.length > 0 && s === 'waiting' && (
        <p className="rs-ask small">
          {plural(draft.questions.length, 'question')} for you before approving. Open the slip to read {draft.questions.length === 1 ? 'it' : 'them'}.
        </p>
      )}
      {draft.decision_note && <p className="rs-note">“{draft.decision_note}”</p>}

      <div className="rs-actions">
        {s === 'waiting' && (
          <Button variant="approve" onClick={() => act.mutate('approve')} busy={busy === 'approve'} disabled={act.isPending}>
            Approve
          </Button>
        )}
        {canDecide &&
          (confirm === 'reject' ? (
            <Button variant="danger" onClick={() => act.mutate('reject')} busy={busy === 'reject'} disabled={act.isPending}>
              Yes, reject it
            </Button>
          ) : (
            <Button variant="quiet" onClick={() => setConfirm('reject')} disabled={act.isPending}>
              Reject
            </Button>
          ))}
        {s === 'approved' &&
          (confirm === 'receive' ? (
            <Button variant="primary" onClick={() => act.mutate('receive')} busy={busy === 'receive'}>
              Yes, every case arrived
            </Button>
          ) : (
            <Button variant="primary" onClick={() => setConfirm('receive')}>
              Mark received
            </Button>
          ))}
        {canDecide && !noting && (
          <Button variant="ghost" size="sm" onClick={() => setNoting(true)}>
            Add a note
          </Button>
        )}
        <Button variant="ghost" size="sm" className="rs-toggle" onClick={onToggle} aria-expanded={open} aria-controls={detailId}>
          {open ? 'Hide lines' : 'Show lines and reasons'}
        </Button>
      </div>
      {confirm === 'receive' && (
        <p className="small muted rs-confirm">This adds every approved case to stock in one go. Check the delivery first.</p>
      )}
      {canDecide && noting && (
        <div className="rs-note-field">
          <Field label="Note for the record" hint="Saved with your approval or rejection.">
            <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} autoFocus />
          </Field>
        </div>
      )}

      {open && (
        <div id={detailId}>
          <DraftDetailView id={draft.po_draft_id} fallback={draft} />
        </div>
      )}
    </Slip>
  )
}

function DraftDetailView({ id, fallback }: { id: string; fallback: Draft }) {
  const q = useQuery({
    queryKey: ['drafts', 'detail', id],
    queryFn: () => api.get<DraftDetail>(`/api/v1/replenishment/drafts/${encodeURIComponent(id)}`),
  })
  const d: Draft = q.data ?? fallback
  return (
    <div className="rs-detail">
      {d.lines.length > 0 ? (
        <div className="table-wrap">
          <table className="table rs-lines">
            <thead>
              <tr>
                <th>Product</th>
                <th className="right">Cases</th>
                <th className="right rs-hide-sm">Rate per case</th>
                <th className="right">Amount</th>
                <th className="rs-hide-sm">Sure?</th>
              </tr>
            </thead>
            <tbody>
              {d.lines.map((l) => (
                <tr key={l.sku_id}>
                  <td>
                    <strong className="rs-line-name">{l.sku_name}</strong>
                    <details className="rs-why">
                      <summary>Why this many</summary>
                      <p>{l.reason_en}</p>
                      <p className="rs-hi" lang="hi">
                        {l.reason_hi}
                      </p>
                    </details>
                  </td>
                  <td className="right">
                    <b className="rs-cases">{n(l.cases)}</b>
                    <span className="rs-sub">
                      × {n(l.case_pack)} = {n(l.pieces)} pcs
                    </span>
                  </td>
                  <td className="right num rs-hide-sm">{l.price_per_case.display}</td>
                  <td className="right num">{l.line_total.display}</td>
                  <td className="rs-hide-sm">
                    <Tag tone={CONFIDENCE_TONE[l.confidence.level] ?? 'quiet'} title={l.confidence.basis}>
                      {humanize(l.confidence.level)}
                    </Tag>
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td>Total</td>
                <td className="right">{n(d.total_cases)}</td>
                <td className="rs-hide-sm" />
                <td className="right num">{d.total.display}</td>
                <td className="rs-hide-sm" />
              </tr>
            </tfoot>
          </table>
        </div>
      ) : (
        <p className="muted small">No line was worth ordering right now.</p>
      )}

      {d.held_lines.length > 0 && (
        <section className="rs-held">
          <h3>Held back for you</h3>
          <ul>
            {d.held_lines.map((h, i) => (
              <li key={`${h.sku_id}-${i}`}>
                <div className="rs-held-head">
                  <strong>{h.sku_name}</strong>
                  <span className="small">
                    {n(h.held_cases)} of {plural(h.requested_cases, 'case')} held
                    {h.requested_by !== 'engine' && `, asked by ${h.requested_by}`}
                  </span>
                </div>
                <p className="small">{h.reason_en}</p>
                <span className="rs-codes">
                  {h.reason_codes.map((c) => (
                    <Tag key={c} tone="khata">
                      {humanize(c)}
                    </Tag>
                  ))}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {d.questions.length > 0 && (
        <section className="rs-questions">
          <h3>Questions for you</h3>
          <ul>
            {d.questions.map((q2, i) => (
              <li key={i}>
                <span>{q2.question_en}</span>
                <span className="rs-hi" lang="hi">
                  {q2.question_hi}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="rs-summary">
        <p className="rs-hi" lang="hi">
          {d.summary_hi}
        </p>
      </section>

      <section className="rs-audit">
        <h3>Trail</h3>
        {q.isError ? (
          <p className="small muted">Could not load the trail.</p>
        ) : q.isLoading ? (
          <Loading />
        ) : (
          <ol>
            {(q.data?.audit ?? []).map((a) => (
              <li key={a.seq}>
                <span className="rs-audit-when">{when(a.at)}</span>
                <span>
                  {AUDIT_TEXT[a.event] ?? humanize(a.event)}
                  {typeof a.payload.note === 'string' && a.payload.note && <span className="muted">, “{a.payload.note}”</span>}
                </span>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  )
}

// New draft ------------------------------------------------------------------------------

interface DraftLine {
  sku: Pick<Sku, 'sku_id' | 'name' | 'pieces_per_case'>
  lead: string
  pack: string
  price: string
  moq: string
}

function NewDraft({
  suppliers,
  onCancel,
  onCreated,
}: {
  suppliers: string[]
  onCancel: () => void
  onCreated: (d: Draft) => void
}) {
  const toast = useToast()
  const qc = useQueryClient()
  const listId = useId()
  const [supplier, setSupplier] = useState('')
  const [budget, setBudget] = useState('')
  const [lines, setLines] = useState<DraftLine[]>([])
  const [tried, setTried] = useState(false)

  const toPaise = (r: string) => Math.round(Number(r) * 100)
  const lineOk = (l: DraftLine) =>
    l.lead.trim() !== '' &&
    Number.isInteger(Number(l.lead)) &&
    Number(l.lead) >= 0 &&
    Number.isInteger(Number(l.pack)) &&
    Number(l.pack) > 0 &&
    toPaise(l.price) > 0 &&
    (l.moq.trim() === '' || (Number.isInteger(Number(l.moq)) && Number(l.moq) >= 1))
  const budgetOk = budget.trim() === '' || (Number.isFinite(Number(budget)) && Number(budget) >= 0)
  const ok = supplier.trim() !== '' && lines.length > 0 && lines.every(lineOk) && budgetOk

  const create = useMutation({
    mutationFn: () =>
      api.post<Draft>('/api/v1/replenishment/drafts', {
        terms: lines.map((l) => ({
          sku_id: l.sku.sku_id,
          supplier_id: supplier.trim(),
          lead_time_days: Number(l.lead),
          case_pack: Number(l.pack),
          price_per_case_paise: toPaise(l.price),
          ...(l.moq.trim() ? { moq_cases: Number(l.moq) } : {}),
        })),
        ...(budget.trim() ? { cash_budget_paise: toPaise(budget) } : {}),
      }),
    onSuccess: (d) => {
      toast(
        d.lines.length
          ? `Draft No. ${slipNo(d.po_draft_id)} ready: ${plural(d.lines.length, 'line')}, ${d.total.display}.`
          : `Draft No. ${slipNo(d.po_draft_id)} made, but nothing needs ordering right now.`,
        d.lines.length ? 'patti' : 'haldi',
      )
      qc.invalidateQueries({ queryKey: ['drafts'] })
      onCreated(d)
    },
    onError: (e) => toast(e instanceof Error ? e.message : 'Could not make the draft.', 'khata'),
  })

  function update(i: number, patch: Partial<DraftLine>) {
    setLines((xs) => xs.map((x, j) => (j === i ? { ...x, ...patch } : x)))
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    setTried(true)
    if (ok) create.mutate()
  }

  const lastLead = lines.at(-1)?.lead ?? '3'

  return (
    <Panel className="rs-new" title="New purchase order draft">
      <form onSubmit={submit} className="rs-new-form" noValidate>
        <p className="small muted">
          Enter what this supplier charges you. The desk looks at the last eight weeks of approved orders and today’s stock, then suggests cases for each
          product. One supplier per draft.
        </p>
        <div className="rs-new-top">
          <Field label="Supplier" hint="The company, CFA or super-stockist you buy from.">
            <input
              value={supplier}
              onChange={(e) => setSupplier(e.target.value)}
              list={listId}
              placeholder="For example HUL-CFA-DELHI"
              aria-invalid={tried && !supplier.trim()}
              required
            />
          </Field>
          <datalist id={listId}>
            {suppliers.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
          <Field label="Cash budget (₹)" hint="Optional. Anything above it is deferred to the next order.">
            <input type="number" inputMode="decimal" min={0} step="any" value={budget} onChange={(e) => setBudget(e.target.value)} aria-invalid={!budgetOk} />
          </Field>
        </div>

        <div className="rs-new-lines">
          <div className="rs-new-lines-head">
            <h3>Products from this supplier</h3>
            <div className="rs-new-add">
              <SkuSearch
                label="Add a product"
                placeholder="Add a product"
                exclude={lines.map((l) => l.sku.sku_id)}
                onPick={(sku) =>
                  setLines((xs) => [
                    ...xs,
                    {
                      sku: { sku_id: sku.sku_id, name: sku.name, pieces_per_case: sku.pieces_per_case },
                      lead: lastLead,
                      pack: String(sku.pieces_per_case),
                      price: '',
                      moq: '',
                    },
                  ])
                }
              />
            </div>
          </div>

          {lines.length === 0 ? (
            <p className={clsx('small rs-new-empty', tried ? 'rs-bad' : 'muted')}>Add at least one product the supplier sells you.</p>
          ) : (
            <ul className="rs-new-rows">
              <li className="rs-new-row rs-new-row-head" aria-hidden>
                <span>Product</span>
                <span>Delivery days</span>
                <span>Pieces per case</span>
                <span>Your rate per case (₹)</span>
                <span>Minimum cases</span>
                <span />
              </li>
              {lines.map((l, i) => {
                const bad = tried && !lineOk(l)
                return (
                  <li key={l.sku.sku_id} className={clsx('rs-new-row', bad && 'is-bad')}>
                    <span className="rs-new-name">
                      {l.sku.name}
                      {Number(l.pack) > 0 && Number(l.pack) !== l.sku.pieces_per_case && (
                        <span className="small rs-warn"> Catalogue says {n(l.sku.pieces_per_case)} per case</span>
                      )}
                    </span>
                    <label>
                      <span className="rs-new-label">Delivery days</span>
                      <input className="input" type="number" inputMode="numeric" min={0} step={1} value={l.lead} onChange={(e) => update(i, { lead: e.target.value })} />
                    </label>
                    <label>
                      <span className="rs-new-label">Pieces per case</span>
                      <input className="input" type="number" inputMode="numeric" min={1} step={1} value={l.pack} onChange={(e) => update(i, { pack: e.target.value })} />
                    </label>
                    <label>
                      <span className="rs-new-label">Your rate per case (₹)</span>
                      <input
                        className="input"
                        type="number"
                        inputMode="decimal"
                        min={0}
                        step="any"
                        value={l.price}
                        placeholder="0"
                        onChange={(e) => update(i, { price: e.target.value })}
                        aria-invalid={tried && !(toPaise(l.price) > 0)}
                      />
                    </label>
                    <label>
                      <span className="rs-new-label">Minimum cases</span>
                      <input className="input" type="number" inputMode="numeric" min={1} step={1} value={l.moq} placeholder="1" onChange={(e) => update(i, { moq: e.target.value })} />
                    </label>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="rs-remove"
                      onClick={() => setLines((xs) => xs.filter((_, j) => j !== i))}
                      aria-label={`Remove ${l.sku.name}`}
                    >
                      <Trash2 aria-hidden />
                    </Button>
                  </li>
                )
              })}
            </ul>
          )}
          {tried && lines.some((l) => !lineOk(l)) && (
            <p className="small rs-bad">Every product needs delivery days, pieces per case and your rate per case.</p>
          )}
        </div>

        <div className="rs-new-actions">
          <Button variant="primary" type="submit" busy={create.isPending}>
            Make the draft
          </Button>
          <Button type="button" variant="quiet" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}
