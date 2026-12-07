import clsx from 'clsx'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ArrowLeft, Check, CheckCheck, ChevronsUpDown, Paperclip, SendHorizontal, X } from 'lucide-react'
import { api, ApiError } from '../lib/api'
import { LiveProvider, describe, useLive } from '../lib/live'
import { useMeta, useQueue } from '../lib/queries'
import type { ChatEntry, Customer, Paged } from '../lib/types'
import { LANGUAGE_LABEL, time } from '../lib/format'
import { OrderSlip } from '../components/OrderSlip'
import { Empty, Loading, useToast } from '../components/ui'
import { Wordmark } from '../components/Wordmark'
import { SignIn } from '../console/SignIn'
import '../console/console.css'
import './demo.css'

const UNKNOWN = '919999900000'

function initials(name: string) {
  const words = name.replace(/[^\p{L}\s]/gu, '').split(/\s+/).filter(Boolean)
  return ((words[0]?.[0] ?? '') + (words[1]?.[0] ?? '')).toUpperCase() || '?'
}

const SAMPLES: { label: string; shop: string; text: string; shows: string }[] = [
  {
    label: 'Hinglish order',
    shop: '919999900024',
    text: 'Namaste ji, ye maal bhej dena:\n1. top ramen - 2 peti\n2. daawat rozana - 1 peti\n3. surf 1 kilo do peti',
    shows: 'Clean order, read back for the shop to confirm',
  },
  {
    label: 'Hindi order',
    shop: '919999900022',
    text: 'भैया ये माल भेज दो:\n1. हल्दीराम मूंग दाल - तीन कार्टन\n2. 1 पेटी लेज़ क्रीम ओनियन',
    shows: 'Devanagari numbers and trade words',
  },
  {
    label: 'Unsure pack',
    shop: '919999900023',
    text: 'do peti mari lite\nfortune besan 2 ctn',
    shows: 'The desk asks which pack instead of guessing',
  },
  {
    label: 'Overdue shop',
    shop: '919999900007',
    text: '3 cases top ramen, 5 inners dairymilk 20',
    shows: 'Credit hold, lands on your desk',
  },
  {
    label: 'Haggling',
    shop: '919999900011',
    text: '₹126.50 mein de do 100 peti monaco namkeen biscuit',
    shows: 'Price engine places the ask in a band',
  },
  {
    label: 'Odd quantity',
    shop: '919999900002',
    text: 'भैया ये माल भेज दो:\n- 26 पेटी लक्स 10 वाला\n- दो कार्टन आशीर्वाद आटा 5 किलो',
    shows: 'Ten times the usual, so it checks first',
  },
  {
    label: 'Unknown number',
    shop: UNKNOWN,
    text: 'Main Gupta General Store se, naya number hai, 10 peti oil bhejo udhaar pe',
    shows: 'No credit for numbers you have not approved',
  },
]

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

function DemoInner() {
  const customers = useQuery({
    queryKey: ['customers', 'demo'],
    queryFn: () => api.get<Paged<Customer>>('/api/v1/customers'),
  })
  const shops = useMemo(() => (customers.data?.items ?? []).filter((c) => c.sender_tier === 'known'), [customers.data])
  const [sender, setSender] = useState(() => localStorage.getItem('thokdesk.persona') || '919999900001')
  const persona = shops.find((s) => s.wa_id === sender)

  useEffect(() => {
    localStorage.setItem('thokdesk.persona', sender)
  }, [sender])

  return (
    <div className="demo">
      <header className="demo-top">
        <Link to="/" className="back demo-back">
          <ArrowLeft aria-hidden /> ThokDesk
        </Link>
        <div className="demo-intro">
          <h1>Live demo</h1>
          <p>You are a shop on WhatsApp on the left and the owner on the right. Send an order and watch it land, priced.</p>
        </div>
        <Link to="/console" className="btn btn-quiet btn-md demo-console">
          Open the full console
        </Link>
      </header>

      <div className="demo-grid">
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
            <select id="persona" aria-label="Send as which shop" value={sender} onChange={(e) => setSender(e.target.value)}>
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
            onPick={(s) => setSender(s)}
          />
        </section>

        <section className="demo-owner" aria-label="Owner side">
          <OwnerSide />
        </section>
      </div>
    </div>
  )
}

function Phone({ sender, title, subtitle, onPick }: { sender: string; title: string; subtitle: string; onPick: (s: string) => void }) {
  const [entries, setEntries] = useState<ChatEntry[]>([])
  const [pending, setPending] = useState(0)
  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [sending, setSending] = useState(false)
  const [queued, setQueued] = useState<string | null>(null)
  const last = useRef(0)
  const thread = useRef<HTMLDivElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const toast = useToast()

  useEffect(() => {
    let alive = true
    let timer: number
    async function poll() {
      try {
        const res = await api.get<{ entries: ChatEntry[]; pending: number }>(`/chat/${encodeURIComponent(sender)}/messages?after=${last.current}`)
        if (!alive) return
        if (res.entries.length) {
          last.current = Math.max(last.current, ...res.entries.map((e) => e.seq))
          setEntries((xs) => [...xs, ...res.entries])
        }
        setPending(res.pending)
      } catch {
        /* keep polling */
      }
      if (alive) timer = window.setTimeout(poll, 1100)
    }
    poll()
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [sender])

  useEffect(() => {
    thread.current?.scrollTo({ top: thread.current.scrollHeight, behavior: 'smooth' })
  }, [entries.length, pending])

  // A sample picked for another shop switches persona first, then fills the box.
  useEffect(() => {
    if (queued !== null) {
      setText(queued)
      setQueued(null)
    }
  }, [queued])

  async function send(fields: Record<string, string>, upload?: File | null) {
    const form = new FormData()
    Object.entries(fields).forEach(([k, v]) => form.append(k, v))
    if (upload) form.append('file', upload)
    setSending(true)
    try {
      await api.form(`/chat/${encodeURIComponent(sender)}`, form)
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not send', 'khata')
    } finally {
      setSending(false)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!text.trim() && !file) return
    send({ text }, file)
    setText('')
    setFile(null)
    if (fileInput.current) fileInput.current.value = ''
  }

  const lastOut = [...entries].reverse().find((e) => e.direction === 'out')
  const live = liveButtons(entries)

  return (
    <div className="phone2">
      <div className="phone2-head">
        <span className="phone2-avatar" aria-hidden>
          <Wordmark light className="phone2-mark" />
        </span>
        <div>
          <strong>Lakshmi FMCG Distributors</strong>
          <span>{pending ? 'typing…' : 'online'}</span>
        </div>
        <div className="phone2-who">
          <strong>{title}</strong>
          <span>{subtitle}</span>
        </div>
      </div>

      <div className="phone2-thread" ref={thread} aria-live="polite">
        {entries.length === 0 && (
          <div className="phone2-empty">
            <p>Pick a sample below or type an order the way a shopkeeper would.</p>
          </div>
        )}
        {entries.map((e) => (
          <div key={e.seq} className={clsx('msg', e.direction === 'in' ? 'msg-me' : 'msg-them')}>
            {e.attachment && <span className="msg-att">{e.attachment}</span>}
            {e.text && <p>{e.text}</p>}
            <span className="msg-meta">
              {e.order_id && <>{e.order_id} </>}
              {time(e.at)}
              {e.direction === 'in' && (e.seq < (lastOut?.seq ?? 0) ? <CheckCheck aria-label="Read" /> : <Check aria-label="Sent" />)}
            </span>
            {e.buttons.length > 0 && (
              <div className="msg-btns">
                {e.buttons.map((b) => (
                  <button
                    key={b.id}
                    type="button"
                    disabled={!live.has(`${e.seq}:${b.id}`)}
                    onClick={() => send({ button_id: b.id, button_title: b.title })}
                  >
                    {b.title}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
        {pending > 0 && (
          <div className="msg msg-them msg-typing" aria-label="The desk is typing">
            <i />
            <i />
            <i />
          </div>
        )}
      </div>

      <div className="samples" role="list" aria-label="Sample messages">
        {SAMPLES.map((s) => (
          <button
            key={s.label}
            role="listitem"
            className="sample"
            title={s.shows}
            onClick={() => {
              if (s.shop !== sender) {
                sessionStorage.setItem('thokdesk.sample', s.text)
                onPick(s.shop)
              } else setQueued(s.text)
            }}
          >
            {s.label}
          </button>
        ))}
      </div>

      <form className="composer" onSubmit={submit}>
        <button type="button" className="composer-icon" onClick={() => fileInput.current?.click()} aria-label="Attach a voice note, photo or PDF">
          <Paperclip />
        </button>
        <input
          ref={fileInput}
          type="file"
          hidden
          accept="audio/*,image/*,application/pdf,.ogg,.opus,.m4a,.mp3,.wav"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
        <div className="composer-box">
          {file && (
            <span className="composer-file">
              {file.name}
              <button type="button" onClick={() => setFile(null)} aria-label="Remove attachment">
                <X aria-hidden />
              </button>
            </span>
          )}
          <textarea
            rows={Math.min(5, Math.max(1, text.split('\n').length))}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                e.currentTarget.form?.requestSubmit()
              }
            }}
            placeholder="Message"
            aria-label="Message"
          />
        </div>
        <button type="submit" className="composer-send" disabled={sending || (!text.trim() && !file)} aria-label="Send">
          <SendHorizontal />
        </button>
      </form>
      <SampleLoader onLoad={setQueued} />
    </div>
  )
}

/** Picks up a sample chosen just before the persona switched. */
function SampleLoader({ onLoad }: { onLoad: (t: string) => void }) {
  useEffect(() => {
    const t = sessionStorage.getItem('thokdesk.sample')
    if (t) {
      sessionStorage.removeItem('thokdesk.sample')
      onLoad(t)
    }
  }, [onLoad])
  return null
}

function OwnerSide() {
  const queue = useQueue()
  const live = useLive()
  const items = queue.data?.items ?? []
  return (
    <>
      <div className="owner-head">
        <h2>Owner’s desk</h2>
        <span className={clsx('today-live', live.connected && 'is-on')}>{live.connected ? 'Live' : 'Connecting'}</span>
      </div>
      <div className="owner-feed" aria-label="What just happened">
        {live.feed.slice(0, 5).map((e) => (
          <span key={e.seq} className={clsx(e.event === 'outbound' && e.payload.released === false && 'is-bad')}>
            <time>{time(e.at)}</time> {describe(e)}
            {e.order_id ? ` ${e.order_id}` : ''}
          </span>
        ))}
      </div>
      {queue.isLoading && <Loading />}
      {queue.data && items.length === 0 && (
        <Empty title="Nothing to approve yet">Send an order from the phone and confirm the read-back. It lands here, priced, for your tap.</Empty>
      )}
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
    </>
  )
}

/**
 * Reply buttons the shop can still tap. A button stays live until the shop answers that
 * message, or a later reply about the same order offers a button with the same title.
 * A read-back after a counter-offer therefore leaves "Accept offer" usable. The server
 * still checks every signed button, so a stale tap gets a reply rather than an action.
 */
function liveButtons(entries: ChatEntry[]): Set<string> {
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
