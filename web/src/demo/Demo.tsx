import clsx from 'clsx'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { DragEvent, FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  ArrowDown,
  ArrowLeft,
  Check,
  CheckCheck,
  ChevronsUpDown,
  FileText,
  Paperclip,
  RotateCcw,
  SendHorizontal,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react'
import { api, ApiError } from '../lib/api'
import { LiveProvider, describe, useLive } from '../lib/live'
import { useMeta, useQueue } from '../lib/queries'
import type { AuditEntry, Customer, Paged } from '../lib/types'
import { LANGUAGE_LABEL, reason, time } from '../lib/format'
import { OrderSlip } from '../components/OrderSlip'
import { Empty, Loading, Tabs, useToast } from '../components/ui'
import { Wordmark } from '../components/Wordmark'
import { SignIn } from '../console/SignIn'
import {
  SAMPLES,
  UNKNOWN,
  checkUpload,
  fileSize,
  gateNote,
  guideFor,
  isHidden,
  orderIdsOf,
  sampleFile,
  scenarioByKey,
  shopRecords,
  useChat,
  useGateRecords,
  usePinnedOrder,
  useSinceMarks,
} from './data'
import type { DemoChatEntry, GateNote, Scenario, SinceMark, UploadKind } from './data'
import { PinnedOrder } from './PinnedOrder'
import { BriefRun } from './BriefRun'
import { OrderJson } from './OrderJson'
import { Steps } from './Steps'
import '../console/console.css'
import './demo.css'

function initials(name: string) {
  const words = name.replace(/[^\p{L}\s]/gu, '').split(/\s+/).filter(Boolean)
  return ((words[0]?.[0] ?? '') + (words[1]?.[0] ?? '')).toUpperCase() || '?'
}

interface Prefill {
  sender: string
  text: string
  nonce: number
  /** A synthetic sample file to attach (photo or PDF samples). */
  file?: File
}

export default function Demo() {
  return <Gate />
}

function Gate() {
  const meta = useMeta()
  if (meta.isLoading)
    return (
      <div className="console-boot">
        <Wordmark />
        <Loading />
      </div>
    )
  if (meta.error instanceof ApiError && meta.error.status === 401) return <SignIn onDone={() => meta.refetch()} />
  return (
    <LiveProvider>
      <DemoInner />
    </LiveProvider>
  )
}

function reducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function DemoInner() {
  const customers = useQuery({
    queryKey: ['customers', 'demo'],
    queryFn: () => api.get<Paged<Customer>>('/api/v1/customers'),
  })
  const shops = useMemo(() => (customers.data?.items ?? []).filter((c) => c.sender_tier === 'known' && !c.guest && c.wa_id), [customers.data])
  const toast = useToast()

  // ?scenario=<key> picks the shop and fills the message box. It never sends by itself.
  const [params, setParams] = useSearchParams()
  const scenarioKey = params.get('scenario')
  const [applied, setApplied] = useState<string | null>(scenarioKey)
  const [sender, setSender] = useState(() => scenarioByKey(scenarioKey)?.shop ?? (localStorage.getItem('thokdesk.persona') || '919999900001'))
  const [prefill, setPrefill] = useState<Prefill | null>(() => {
    const s = scenarioByKey(scenarioKey)
    return s ? { sender: s.shop, text: s.text, nonce: 1 } : null
  })
  if (scenarioKey !== applied) {
    // The link changed while the page was open (for example a scenario link clicked again).
    setApplied(scenarioKey)
    const s = scenarioByKey(scenarioKey)
    if (s) {
      setSender(s.shop)
      setPrefill({ sender: s.shop, text: s.text, nonce: (prefill?.nonce ?? 0) + 1 })
    }
  }
  const persona = shops.find((s) => s.wa_id === sender)

  // A sample with a media file (a ?scenario= link or a picked chip) attaches it once fetched.
  const fileFor = prefill && !prefill.file ? scenarioByKey(applied)?.file : undefined
  useEffect(() => {
    const s = scenarioByKey(applied)
    if (!fileFor || !s) return
    let alive = true
    sampleFile(s)
      .then((file) => {
        if (alive && file) setPrefill((p) => (p && p.sender === s.shop ? { ...p, file, nonce: p.nonce + 1 } : p))
      })
      .catch(() => toast(`Could not load the sample ${s.file?.name}`, 'khata'))
    return () => {
      alive = false
    }
  }, [fileFor, applied, toast])

  useEffect(() => {
    localStorage.setItem('thokdesk.persona', sender)
  }, [sender])

  const chat = useChat(sender)
  const { marks, hide, show } = useSinceMarks()
  const mark = marks[sender]
  const visible = useMemo(() => chat.entries.filter((e) => !isHidden(e, mark)), [chat.entries, mark])
  const hiddenCount = chat.entries.length - visible.length
  const orderIds = useMemo(() => orderIdsOf(visible), [visible])
  const [chosen, setChosen] = useState<string | null>(null)
  const pinnedId = chosen && orderIds.includes(chosen) ? chosen : orderIds[orderIds.length - 1]
  const pinned = usePinnedOrder(pinnedId)
  const pinnedDetail = pinned.data?.order.order_id === pinnedId ? pinned.data : undefined
  const guide = guideFor(visible, pinnedDetail)

  const outCount = visible.filter((e) => e.direction === 'out').length
  const gate = useGateRecords(orderIds, outCount)
  const live = useLive()
  const records = useMemo(() => {
    const byseq = new Map<number, AuditEntry>()
    for (const a of shopRecords([...(gate.data ?? []), ...live.feed])) byseq.set(a.seq, a)
    return [...byseq.values()].map(gateNote)
  }, [gate.data, live.feed])

  function pick(s: Scenario) {
    setApplied(s.key)
    setParams({ scenario: s.key }, { replace: true })
    setSender(s.shop)
    setChosen(null)
    setPrefill({ sender: s.shop, text: s.text, nonce: (prefill?.nonce ?? 0) + 1 })
  }

  function choosePersona(wa: string) {
    setSender(wa)
    setChosen(null)
    if (scenarioKey) {
      setApplied(null)
      setParams({}, { replace: true })
    }
  }

  const [restarting, setRestarting] = useState(false)
  async function startOver() {
    setRestarting(true)
    const changes: Record<string, SinceMark> = {}
    const lastHere = chat.entries[chat.entries.length - 1]
    if (lastHere) changes[sender] = { seq: lastHere.seq, at: lastHere.at }
    const at = SAMPLES.findIndex((s) => s.key === applied)
    const next = SAMPLES[(at + 1) % SAMPLES.length]
    if (next.shop !== sender) {
      try {
        const res = await api.get<{ entries: DemoChatEntry[] }>(`/chat/${encodeURIComponent(next.shop)}/messages?after=0`)
        const last = res.entries[res.entries.length - 1]
        if (last) changes[next.shop] = { seq: last.seq, at: last.at }
      } catch {
        /* nothing earlier to hide */
      }
    }
    hide(changes)
    pick(next)
    setRestarting(false)
    toast(`Fresh run: ${next.label}. Earlier messages are hidden on this screen, not deleted.`, 'quiet')
  }

  const sentOnce = visible.some((e) => e.direction === 'in')

  function focusShop(wa: string) {
    setSender(wa)
    setChosen(null)
    if (scenarioKey) {
      setApplied(null)
      setParams({}, { replace: true })
    }
    document.getElementById('demo-grid')?.scrollIntoView({ behavior: reducedMotion() ? 'auto' : 'smooth', block: 'start' })
  }

  return (
    <div className="demo">
      <header className="demo-top">
        <Link to="/" className="back demo-back">
          <ArrowLeft aria-hidden /> ThokDesk
        </Link>
        <div className="demo-intro">
          <div className="demo-title">
            <h1>Live demo</h1>
            <span className="demo-synth" title="Shops, rates, stock and balances are made up for this demo">
              Synthetic demo data
            </span>
          </div>
          <p>You are a shop on WhatsApp on the left and the owner on the right. Send an order and watch it land, priced.</p>
        </div>
        <Link to="/console" className="btn btn-quiet btn-md demo-console">
          Open the full console
        </Link>
      </header>

      <div className="demo-guide">
        <Steps guide={guide} />
        <button type="button" className="btn btn-ghost btn-sm demo-restart" onClick={startOver} disabled={restarting}>
          <RotateCcw aria-hidden /> Start over
        </button>
      </div>

      <div className="demo-grid" id="demo-grid">
        <section className="demo-shop" aria-label="Shop side">
          <div className={clsx('persona', !persona && 'is-unknown')}>
            <span className="persona-avatar" aria-hidden>
              {persona ? initials(persona.shop_name) : '?'}
            </span>
            <span className="persona-text" aria-hidden>
              <span className="persona-label">Sending as</span>
              <strong>{persona?.shop_name ?? 'An unknown number'}</strong>
              <span className="persona-sub">{persona ? persona.area : 'Not a registered shop'}</span>
            </span>
            <ChevronsUpDown className="persona-chevron" aria-hidden />
            <select id="persona" aria-label="Send as which shop" value={sender} onChange={(e) => choosePersona(e.target.value)}>
              {shops.map((s) => (
                <option key={s.wa_id} value={s.wa_id}>
                  {s.shop_name}, {s.area}
                </option>
              ))}
              <option value={UNKNOWN}>An unknown number</option>
            </select>
          </div>
          <Phone
            key={sender}
            sender={sender}
            title={persona?.shop_name ?? 'Unknown number'}
            subtitle={persona ? `${persona.area}, writes in ${LANGUAGE_LABEL[persona.preferred_language] ?? persona.preferred_language}` : 'Not a registered shop'}
            entries={visible}
            pending={chat.pending}
            records={records}
            hiddenCount={hiddenCount}
            hiddenSince={mark?.at}
            onShowHidden={() => show(sender)}
            prefill={prefill && prefill.sender === sender ? prefill : null}
            onPick={pick}
          />
          {sentOnce && (
            <a
              className="demo-jump"
              href="#owner-desk"
              onClick={(e) => {
                e.preventDefault()
                const target = document.getElementById(pinnedDetail ? 'pinned-order' : 'owner-desk')
                target?.scrollIntoView({ behavior: reducedMotion() ? 'auto' : 'smooth', block: 'start' })
                target?.focus({ preventScroll: true })
              }}
            >
              See it on the owner’s desk <ArrowDown aria-hidden />
            </a>
          )}
        </section>

        <section className="demo-owner" id="owner-desk" tabIndex={-1} aria-label="Owner side">
          <OwnerSide
            orderIds={orderIds}
            pinnedId={pinnedId}
            pinned={pinnedDetail}
            pinnedLoading={!!pinnedId && !pinnedDetail && !pinned.error}
            onChoose={setChosen}
          />
        </section>
      </div>

      <BriefRun onFocus={focusShop} />
    </div>
  )
}

type ThreadItem = { kind: 'msg'; at: number; seq: number; e: DemoChatEntry } | { kind: 'held'; at: number; seq: number; g: GateNote }

/** The released gate record for one bubble: same order, same text, nearest in time. */
function releasedFor(e: DemoChatEntry, records: GateNote[]): GateNote | undefined {
  const at = Date.parse(e.at)
  let best: GateNote | undefined
  for (const r of records) {
    if (!r.released || r.text !== e.text || (r.order_id ?? null) !== (e.order_id ?? null)) continue
    if (!best || Math.abs(Date.parse(r.at) - at) < Math.abs(Date.parse(best.at) - at)) best = r
  }
  return best
}

/** Samples shown as cards in an empty chat; the rest stay in the chip row. */
const START_CARDS = 6
const KIND_LABEL: Record<UploadKind, string> = { audio: 'Voice note', image: 'Photo', pdf: 'PDF' }

function Phone({
  sender,
  title,
  subtitle,
  entries,
  pending,
  records,
  hiddenCount,
  hiddenSince,
  onShowHidden,
  prefill,
  onPick,
}: {
  sender: string
  title: string
  subtitle: string
  entries: DemoChatEntry[]
  pending: number
  records: GateNote[]
  hiddenCount: number
  hiddenSince?: string
  onShowHidden: () => void
  prefill: Prefill | null
  onPick: (s: Scenario) => void
}) {
  const [text, setText] = useState(prefill?.text ?? '')
  const [seen, setSeen] = useState(prefill?.nonce ?? 0)
  const [upload, setUpload] = useState<{ file: File; kind: UploadKind } | null>(() => {
    const res = prefill?.file ? checkUpload(prefill.file) : null
    return res && !('error' in res) ? res : null
  })
  if (prefill && prefill.nonce !== seen) {
    setSeen(prefill.nonce)
    setText(prefill.text)
    const res = prefill.file ? checkUpload(prefill.file) : null
    setUpload(res && !('error' in res) ? res : null)
  }
  const [problem, setProblem] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const [sending, setSending] = useState(false)
  const thread = useRef<HTMLDivElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const textBox = useRef<HTMLTextAreaElement>(null)
  const toast = useToast()

  const preview = useMemo(() => (upload && upload.kind !== 'pdf' ? URL.createObjectURL(upload.file) : null), [upload])
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview)
  }, [preview])

  useEffect(() => {
    thread.current?.scrollTo({ top: thread.current.scrollHeight, behavior: reducedMotion() ? 'auto' : 'smooth' })
  }, [entries.length, pending])

  function choose(f: File | null | undefined) {
    if (!f) return
    const res = checkUpload(f)
    if ('error' in res) {
      setProblem(res.error)
      return
    }
    setProblem(null)
    setUpload(res)
  }

  function clearUpload() {
    setUpload(null)
    if (fileInput.current) fileInput.current.value = ''
  }

  async function send(fields: Record<string, string>, file?: File | null): Promise<boolean> {
    const form = new FormData()
    Object.entries(fields).forEach(([k, v]) => form.append(k, v))
    if (file) form.append('file', file)
    setSending(true)
    try {
      await api.form(`/chat/${encodeURIComponent(sender)}`, form)
      setProblem(null)
      return true
    } catch (e) {
      const msg = e instanceof Error ? e.message : 'Could not send'
      setProblem(`Not sent: ${msg}. Your message is still in the box.`)
      toast(msg, 'khata')
      return false
    } finally {
      setSending(false)
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (sending || (!text.trim() && !upload)) return
    // Clear the box only once the server has the message, so a failed send loses nothing.
    if (await send({ text }, upload?.file)) {
      setText('')
      clearUpload()
    }
  }

  function onDrag(e: DragEvent) {
    if (!e.dataTransfer.types.includes('Files')) return
    e.preventDefault()
    setDragging(e.type !== 'dragleave' || e.currentTarget.contains(e.relatedTarget as Node | null))
  }

  function onDrop(e: DragEvent) {
    if (!e.dataTransfer.files.length) return
    e.preventDefault()
    setDragging(false)
    choose(e.dataTransfer.files[0])
    textBox.current?.focus()
  }

  const lastOut = [...entries].reverse().find((e) => e.direction === 'out')
  const live = liveButtons(entries)
  const waiting = entries.length > 0 && entries[entries.length - 1].direction === 'in'

  const items: ThreadItem[] = useMemo(() => {
    const since = hiddenSince ? Date.parse(hiddenSince) : 0
    const ids = new Set(entries.map((e) => e.order_id).filter(Boolean))
    const held = records.filter((r) => !r.released && r.order_id && ids.has(r.order_id) && Date.parse(r.at) > since)
    return [
      ...entries.map((e): ThreadItem => ({ kind: 'msg', at: Date.parse(e.at), seq: e.seq, e })),
      ...held.map((g): ThreadItem => ({ kind: 'held', at: Date.parse(g.at), seq: g.seq, g })),
    ].sort((a, b) => a.at - b.at)
  }, [entries, records, hiddenSince])

  return (
    <div
      className={clsx('phone2', dragging && 'is-dragging')}
      onDragEnter={onDrag}
      onDragOver={onDrag}
      onDragLeave={onDrag}
      onDrop={onDrop}
    >
      <div className="phone2-head">
        <span className="phone2-avatar" aria-hidden>
          <Wordmark light className="phone2-mark" />
        </span>
        <div>
          <strong>Lakshmi FMCG Distributors</strong>
          <span>{waiting && pending ? 'typing…' : 'online'}</span>
        </div>
        <div className="phone2-who">
          <strong>{title}</strong>
          <span>{subtitle}</span>
        </div>
      </div>

      <div className="phone2-thread" ref={thread} aria-live="polite">
        {hiddenCount > 0 && (
          <button type="button" className="phone2-hidden" onClick={onShowHidden}>
            {hiddenCount} earlier {hiddenCount === 1 ? 'message' : 'messages'} hidden. Show
          </button>
        )}
        {entries.length === 0 && (
          <div className="phone2-start">
            <p className="phone2-start-title">Send an order the way a shop would</p>
            <div className="phone2-start-grid">
              {SAMPLES.slice(0, START_CARDS).map((s) => (
                <button key={s.key} type="button" className="start-card" onClick={() => onPick(s)}>
                  <strong>{s.label}</strong>
                  <span>{s.file ? 'Synthetic sample file' : s.shows}</span>
                </button>
              ))}
            </div>
            <p className="phone2-start-hint">Or type your own below, or drop a voice note, photo or PDF here.</p>
          </div>
        )}
        {items.map((it) =>
          it.kind === 'held' ? (
            <HeldNote key={`g${it.seq}`} g={it.g} />
          ) : (
            <Bubble
              key={it.e.seq}
              e={it.e}
              read={it.e.seq < (lastOut?.seq ?? 0)}
              gate={it.e.direction === 'out' ? releasedFor(it.e, records) : undefined}
              live={live}
              onTap={(b) => send({ button_id: b.id, button_title: b.title })}
            />
          ),
        )}
        {waiting && pending > 0 && (
          <div className="msg msg-them msg-typing" aria-label="The desk is typing">
            <i />
            <i />
            <i />
          </div>
        )}
      </div>

      <div className="samples-tray">
        <p className="samples-prompt" id={`try-${sender}`}>
          {entries.length === 0 ? 'More to try' : 'Try an order'}
        </p>
        <div className="samples" role="list" aria-labelledby={`try-${sender}`}>
          {(entries.length === 0 ? SAMPLES.slice(START_CARDS) : SAMPLES).map((s) => (
            <button key={s.key} type="button" role="listitem" className="sample" title={s.shows} onClick={() => onPick(s)}>
              {s.label}
              {s.file && <span className="sample-synth">synthetic sample</span>}
            </button>
          ))}
        </div>
      </div>

      {upload && (
        <div className="composer-preview">
          {upload.kind === 'image' && preview && <img src={preview} alt={`Preview of ${upload.file.name}`} />}
          {upload.kind === 'audio' && preview && <audio controls src={preview} aria-label={`Play ${upload.file.name}`} />}
          {upload.kind === 'pdf' && <FileText className="composer-pdf" aria-hidden />}
          <span className="composer-file-meta">
            <strong>{upload.file.name}</strong>
            <span>
              {KIND_LABEL[upload.kind]}, {fileSize(upload.file.size)}
            </span>
          </span>
          <button type="button" onClick={clearUpload} aria-label="Remove attachment">
            <X aria-hidden />
          </button>
        </div>
      )}
      {problem && (
        <p className="composer-problem" role="alert">
          {problem}
        </p>
      )}

      <form className="composer" onSubmit={submit}>
        <button type="button" className="composer-icon" onClick={() => fileInput.current?.click()} aria-label="Attach a voice note, photo or PDF">
          <Paperclip />
        </button>
        <input
          ref={fileInput}
          type="file"
          hidden
          accept="audio/*,image/*,application/pdf,.ogg,.opus,.m4a,.mp3,.wav"
          onChange={(e) => choose(e.target.files?.[0])}
        />
        <div className="composer-box">
          <textarea
            ref={textBox}
            rows={Math.min(5, Math.max(1, text.split('\n').length))}
            value={text}
            readOnly={sending}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                e.currentTarget.form?.requestSubmit()
              }
            }}
            placeholder={upload ? 'Add a note (optional)' : 'Message'}
            aria-label="Message"
          />
        </div>
        <button type="submit" className="composer-send" disabled={sending || (!text.trim() && !upload)} aria-label="Send">
          <SendHorizontal />
        </button>
      </form>

      {dragging && (
        <div className="phone2-drop" aria-hidden>
          <Paperclip />
          <span>Drop a voice note, photo or PDF</span>
          <small>Up to 10 MB</small>
        </div>
      )}
    </div>
  )
}

function Bubble({
  e,
  read,
  gate,
  live,
  onTap,
}: {
  e: DemoChatEntry
  read: boolean
  gate: GateNote | undefined
  live: Set<string>
  onTap: (b: { id: string; title: string }) => void
}) {
  return (
    <div className={clsx('msg-wrap', e.direction === 'in' ? 'is-me' : 'is-them')}>
      <div className={clsx('msg', e.direction === 'in' ? 'msg-me' : 'msg-them')}>
        {e.attachment && <span className="msg-att">{e.attachment}</span>}
        {e.text && <p>{e.text}</p>}
        <span className="msg-meta">
          {e.order_id && <>{e.order_id} </>}
          {time(e.at)}
          {e.direction === 'in' && (read ? <CheckCheck aria-label="Read" /> : <Check aria-label="Sent" />)}
        </span>
        {e.buttons.length > 0 && (
          <div className="msg-btns">
            {e.buttons.map((b) => (
              <button key={b.id} type="button" disabled={!live.has(`${e.seq}:${b.id}`)} onClick={() => onTap(b)}>
                {b.title}
              </button>
            ))}
          </div>
        )}
      </div>
      {gate && (
        <span
          className="gate-note"
          title={`Audit #${gate.seq}: released, ${gate.violations.length} commitment ${gate.violations.length === 1 ? 'violation' : 'violations'}`}
        >
          <ShieldCheck aria-hidden />
          Passed the reply gate
        </span>
      )}
    </div>
  )
}

function HeldNote({ g }: { g: GateNote }) {
  const why = g.reasons.map(reason).join(', ') || 'held'
  return (
    <div className="gate-held" role="note">
      <ShieldAlert aria-hidden />
      <div>
        <strong>Reply held by the gate: {why}</strong>
        {g.violations.map((v, i) => (
          <span key={i}>{v.detail || v.kind.replace(/_/g, ' ')}</span>
        ))}
        {g.text && <q>{g.text.length > 140 ? `${g.text.slice(0, 140)}…` : g.text}</q>}
        <small>Not sent to the shop. Audit #{g.seq}</small>
      </div>
    </div>
  )
}

function OwnerSide({
  orderIds,
  pinnedId,
  pinned,
  pinnedLoading,
  onChoose,
}: {
  orderIds: string[]
  pinnedId: string | undefined
  pinned: ReturnType<typeof usePinnedOrder>['data']
  pinnedLoading: boolean
  onChoose: (id: string) => void
}) {
  const queue = useQueue()
  const live = useLive()
  const [view, setView] = useState<'order' | 'json'>('order')
  const items = (queue.data?.items ?? []).filter((o) => !orderIds.includes(o.order_id))
  return (
    <>
      <div className="owner-head">
        <h2>Owner’s desk</h2>
        <span className={clsx('today-live', live.connected && 'is-on')}>{live.connected ? 'Live' : 'Connecting'}</span>
      </div>
      <div className="owner-feed" aria-label="What just happened">
        <span className="owner-feed-label">Just now</span>
        {live.feed.slice(0, 6).map((e) => (
          <span key={e.seq} className={clsx(e.event === 'outbound' && e.payload.released === false && 'is-bad')}>
            <time>{time(e.at)}</time> {describe(e)}
            {e.order_id ? ` ${e.order_id}` : ''}
          </span>
        ))}
      </div>

      {pinnedId && (
        <section className="owner-pinned" aria-label="Your order from the phone">
          <div className="owner-sub">
            <h3>Your order from the phone</h3>
            {orderIds.length > 1 && (
              <div className="pin-pick" role="group" aria-label="Orders from this chat">
                {orderIds.map((id) => (
                  <button key={id} type="button" className={clsx(id === pinnedId && 'is-on')} aria-pressed={id === pinnedId} onClick={() => onChoose(id)}>
                    {id}
                  </button>
                ))}
              </div>
            )}
          </div>
          {pinned && (
            <Tabs
              value={view}
              onChange={setView}
              options={[
                { value: 'order', label: 'Order' },
                { value: 'json', label: 'JSON' },
              ]}
            />
          )}
          {pinned ? (
            view === 'json' ? (
              <OrderJson orderId={pinned.order.order_id} audit={pinned.audit} />
            ) : (
              <PinnedOrder detail={pinned} />
            )
          ) : pinnedLoading ? (
            <Loading label="Opening the order" />
          ) : null}
        </section>
      )}

      {queue.isLoading && <Loading />}
      {queue.data && items.length === 0 && !pinnedId && (
        <Empty title="Nothing to approve yet">Send an order from the phone and confirm the read-back. It lands here, priced, for your tap.</Empty>
      )}
      {items.length > 0 && (
        <section className="owner-others" aria-label="Other orders on the desk">
          <div className="owner-sub">
            <h3>Other orders on the desk</h3>
            <span>Shared demo: other visitors’ orders show here too.</span>
          </div>
          <div className="owner-list">
            {items.slice(0, 6).map((o) => (
              <OrderSlip key={o.order_id} summary={o} />
            ))}
          </div>
          {items.length > 6 && (
            <Link to="/console/queue" className="owner-more">
              {items.length - 6} more in Approvals
            </Link>
          )}
        </section>
      )}
    </>
  )
}

/**
 * Reply buttons the shop can still tap. A button stays live until the shop answers that
 * message, or a later reply about the same order offers a button with the same title.
 * A read-back after a counter-offer therefore leaves "Accept offer" usable. The server
 * still checks every signed button, so a stale tap gets a reply rather than an action.
 */
function liveButtons(entries: DemoChatEntry[]): Set<string> {
  const live = new Set<string>()
  entries.forEach((e, i) => {
    if (e.direction !== 'out' || e.buttons.length === 0) return
    const later = entries.slice(i + 1)
    const titles = new Set(e.buttons.map((b) => b.title))
    if (later.some((x) => x.direction === 'in' && x.text !== null && titles.has(x.text))) return
    for (const b of e.buttons) {
      const superseded = later.some(
        (x) => x.direction === 'out' && x.order_id === e.order_id && x.buttons.some((y) => y.title === b.title),
      )
      if (!superseded) live.add(`${e.seq}:${b.id}`)
    }
  })
  return live
}
