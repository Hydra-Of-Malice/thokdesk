import clsx from 'clsx'
import { useEffect, useState } from 'react'
import { Check, CircleAlert, Play } from 'lucide-react'
import { api } from '../lib/api'
import { STATUS_LABEL, reason } from '../lib/format'
import type { OrderDetail, OrderStatus } from '../lib/types'
import { Confidence } from '../components/ui'
import { scenarioByKey, sampleFile } from './data'
import type { DemoChatEntry, Scenario } from './data'
import { OrderJson } from './OrderJson'

/** What each case must produce, read from the chat and the stored order, never assumed. */
interface Case {
  key: string
  title: string
  format: string
  language: string
  expectKind: string
  expectStatus: OrderStatus
  expected: string
  /** Show the shop's words beside the matched pack and its confidence. */
  showMatch?: boolean
}

const CASES: Case[] = [
  {
    key: 'hindi',
    title: 'A Hindi order in Devanagari',
    format: 'Text',
    language: 'Hindi',
    expectKind: 'readback',
    expectStatus: 'awaiting_customer_confirmation',
    expected: 'Read back in Hindi for the shop to confirm',
  },
  {
    key: 'chit',
    title: 'A photo of a handwritten chit',
    format: 'Photo',
    language: 'Hinglish',
    expectKind: 'readback',
    expectStatus: 'awaiting_customer_confirmation',
    expected: 'Read from the photo, priced and read back',
    showMatch: true,
  },
  {
    key: 'pdf',
    title: 'A messy reference: a PDF order in the shop’s own item codes',
    format: 'PDF',
    language: 'English',
    expectKind: 'readback',
    expectStatus: 'awaiting_customer_confirmation',
    expected: 'Each code and short description matched to a pack, with confidence',
    showMatch: true,
  },
  {
    key: 'unsure',
    title: 'An unclear pack: it asks instead of guessing',
    format: 'Text',
    language: 'Hinglish',
    expectKind: 'clarification',
    expectStatus: 'needs_clarification',
    expected: 'A question with the possible packs, and no order committed',
  },
  {
    key: 'overdue',
    title: 'Held back by a rule: an overdue shop',
    format: 'Text',
    language: 'English',
    expectKind: 'hold_notice',
    expectStatus: 'held',
    expected: 'Held on credit with the reason, sent to the owner',
  },
]

const KIND_WORDS: Record<string, string> = {
  readback: 'a read-back to confirm',
  clarification: 'a question',
  hold_notice: 'a hold notice',
  refusal: 'a refusal',
  negotiation: 'a price answer',
  confirmation: 'a confirmation',
  info: 'a plain notice',
}
const SETTLED_KINDS = new Set(['readback', 'clarification', 'hold_notice', 'refusal', 'negotiation', 'confirmation'])
const POLL_MS = 1000
const TIMEOUT_MS = 90_000

type Outcome =
  | { state: 'idle' }
  | { state: 'running' }
  | { state: 'done'; ok: boolean; kind: string | null; detail: OrderDetail | null; note: string }

async function lastSeq(shop: string): Promise<number> {
  const res = await api.get<{ entries: DemoChatEntry[] }>(`/chat/${encodeURIComponent(shop)}/messages?after=0`)
  return res.entries.reduce((m, e) => Math.max(m, e.seq), 0)
}

/** Send the sample and wait for the desk's first reply that is not a receipt. */
async function runCase(s: Scenario): Promise<{ reply: DemoChatEntry | null; detail: OrderDetail | null }> {
  const after = await lastSeq(s.shop)
  const form = new FormData()
  form.append('text', s.text)
  const file = await sampleFile(s)
  if (file) form.append('file', file)
  await api.form(`/chat/${encodeURIComponent(s.shop)}`, form)
  const started = Date.now()
  while (Date.now() - started < TIMEOUT_MS) {
    await new Promise((r) => window.setTimeout(r, POLL_MS))
    const res = await api.get<{ entries: DemoChatEntry[] }>(`/chat/${encodeURIComponent(s.shop)}/messages?after=${after}`)
    const out = res.entries.filter((e) => e.direction === 'out')
    // A photo or PDF first gets a receipt ("reading it now"); any further plain notice is final.
    const notices = out.filter((e) => e.kind === 'info')
    const reply = out.find((e) => e.kind && SETTLED_KINDS.has(e.kind)) ?? (notices.length > (file ? 1 : 0) ? notices[notices.length - 1] : undefined)
    if (reply) {
      const detail = reply.order_id ? await api.get<OrderDetail>(`/api/v1/orders/${reply.order_id}`) : null
      return { reply, detail }
    }
  }
  return { reply: null, detail: null }
}

function judge(c: Case, reply: DemoChatEntry | null, detail: OrderDetail | null): Outcome {
  if (!reply) return { state: 'done', ok: false, kind: null, detail, note: 'No reply within 90 seconds. The desk may be busy; run it again.' }
  const status = detail?.order.status
  const ok = reply.kind === c.expectKind && status === c.expectStatus
  const seen = `Replied with ${KIND_WORDS[reply.kind ?? ''] ?? 'a message'}${status ? `; the order is now “${STATUS_LABEL[status]}”` : ''}.`
  return { state: 'done', ok, kind: reply.kind ?? null, detail, note: ok ? seen : `Not the expected result. ${seen} Live stock or credit may have changed.` }
}

export function BriefRun({ onFocus }: { onFocus: (shop: string) => void }) {
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({})
  const [busy, setBusy] = useState(false)
  const [jsonFor, setJsonFor] = useState<string | null>(null)

  useEffect(() => {
    // /demo#brief-run (from /brief and the README): the panel renders after the page loads.
    if (window.location.hash === '#brief-run') document.getElementById('brief-run')?.scrollIntoView({ block: 'start' })
  }, [])

  async function run(c: Case) {
    const s = scenarioByKey(c.key)
    if (!s) return
    onFocus(s.shop)
    setOutcomes((o) => ({ ...o, [c.key]: { state: 'running' } }))
    try {
      const { reply, detail } = await runCase(s)
      setOutcomes((o) => ({ ...o, [c.key]: judge(c, reply, detail) }))
    } catch (e) {
      const note = e instanceof Error ? e.message : 'Could not send'
      setOutcomes((o) => ({ ...o, [c.key]: { state: 'done', ok: false, kind: null, detail: null, note } }))
    }
  }

  async function runAll() {
    setBusy(true)
    setJsonFor(null)
    for (const c of CASES) await run(c)
    setBusy(false)
  }

  async function runOne(c: Case) {
    setBusy(true)
    await run(c)
    setBusy(false)
  }

  const lastOrder = [...CASES]
    .reverse()
    .map((c) => outcomes[c.key])
    .find((o): o is Extract<Outcome, { state: 'done' }> => o?.state === 'done' && !!o.detail)?.detail

  return (
    <section className="brief-run" id="brief-run" aria-labelledby="brief-run-title">
      <div className="brief-run-head">
        <div>
          <h2 id="brief-run-title">The five cases the brief asks for</h2>
          <p>
            Each row sends a synthetic sample to the desk and shows what came back, read from the chat and the stored order. Three input formats
            (text, photo, PDF) and three languages.
          </p>
        </div>
        <button type="button" className="btn btn-md btn-primary" onClick={runAll} disabled={busy}>
          <Play aria-hidden /> Run all five
        </button>
      </div>

      <ol className="brief-rows">
        {CASES.map((c, i) => {
          const o = outcomes[c.key] ?? { state: 'idle' }
          return (
            <li key={c.key} className={clsx('brief-row', o.state === 'done' && (o.ok ? 'is-ok' : 'is-off'))}>
              <span className="brief-no num">{i + 1}</span>
              <div className="brief-main">
                <strong>{c.title}</strong>
                <span className="brief-tags">
                  <span className="tag">{c.format}</span>
                  <span className="tag">{c.language}</span>
                  {scenarioByKey(c.key)?.file && <span className="tag">Synthetic sample</span>}
                </span>
                <span className="brief-expect">Expected: {c.expected}</span>
                {o.state === 'done' && (
                  <span className={clsx('brief-seen', o.ok ? 'is-ok' : 'is-off')}>
                    {o.ok ? <Check aria-hidden /> : <CircleAlert aria-hidden />}
                    {o.note}
                    {o.detail && o.detail.order.reason_codes.length > 0 && c.expectStatus === 'held' && (
                      <> Reason: {o.detail.order.reason_codes.filter((r) => r.includes('credit') || r.includes('overdue')).map(reason).join(', ') || o.detail.order.reason_codes.map(reason).join(', ')}.</>
                    )}
                  </span>
                )}
                {o.state === 'done' && c.showMatch && o.detail && (
                  <ul className="brief-matches" aria-label="What the shop wrote and the pack it matched">
                    {o.detail.view.lines.map((l) => (
                      <li key={l.no}>
                        <q>{l.heard ?? '—'}</q>
                        <span className="brief-arrow" aria-hidden>
                          →
                        </span>
                        <span>{l.product ?? 'no match'}</span>
                        <Confidence value={l.confidence} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <button type="button" className="btn btn-sm btn-quiet brief-go" onClick={() => runOne(c)} disabled={busy}>
                {o.state === 'running' ? 'Running…' : o.state === 'done' ? 'Run again' : 'Run'}
              </button>
            </li>
          )
        })}
      </ol>

      <div className="brief-final">
        <button type="button" className="btn btn-sm btn-quiet" disabled={!lastOrder} onClick={() => setJsonFor(jsonFor ? null : (lastOrder?.order.order_id ?? null))}>
          {jsonFor ? 'Hide the final output' : 'Final output: the last order as JSON'}
        </button>
        {!lastOrder && <span>Run a case first.</span>}
      </div>
      {jsonFor && lastOrder && <OrderJson orderId={jsonFor} audit={lastOrder.audit} />}
    </section>
  )
}
