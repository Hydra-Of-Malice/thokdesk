// Data and state for the side-by-side demo: scenarios, the shop's chat transcript, the order
// this run is following, its invoice and the reply-gate audit. Everything shown comes from
// the API; nothing here invents a number.

import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import type { AuditEntry, ChatEntry, Invoice, Money, OrderDetail, OrderStatus } from '../lib/types'

export const UNKNOWN = '919999900000'

export interface Scenario {
  key: string
  label: string
  shop: string
  text: string
  shows: string
  /** A synthetic media sample under web/public/samples, attached when the sample is picked. */
  file?: { url: string; name: string; type: string }
}

/** Sample messages. `key` is the `?scenario=` value other pages link to. */
export const SAMPLES: Scenario[] = [
  {
    key: 'hinglish',
    label: 'Hinglish order',
    shop: '919999900024',
    text: 'Namaste ji, ye maal bhej dena:\n1. top ramen - 2 peti\n2. daawat rozana - 1 peti\n3. surf 1 kilo do peti',
    shows: 'Clean order, read back for the shop to confirm',
  },
  {
    key: 'hindi',
    label: 'Hindi order',
    shop: '919999900022',
    text: 'भैया ये माल भेज दो:\n1. हल्दीराम मूंग दाल - तीन कार्टन\n2. 1 पेटी लेज़ क्रीम ओनियन',
    shows: 'Devanagari numbers and trade words',
  },
  {
    key: 'chit',
    label: 'Photo of a chit',
    shop: '919999900026',
    text: 'yeh bhejna',
    shows: 'Synthetic handwritten chit: 2 pcs Kurkure Masala 5 wala, 3 pcs Parle G 10 wala',
    file: { url: '/samples/chit.png', name: 'chit.png', type: 'image/png' },
  },
  {
    key: 'pdf',
    label: 'PDF purchase order',
    shop: '919999900027',
    text: '',
    shows: 'Synthetic PO-4471 that names items by the shop’s own codes (FB-10101…) and short descriptions',
    file: { url: '/samples/po-4471.pdf', name: 'po-4471.pdf', type: 'application/pdf' },
  },
  {
    key: 'voice',
    label: 'Hindi voice note',
    shop: '919999900022',
    text: '',
    shows: 'Synthetic Hindi voice note: Parle-G and Maggi order spoken in Hindi, transcribed and priced by the pipeline',
    file: { url: '/samples/voice-hindi.ogg', name: 'voice-hindi.ogg', type: 'audio/ogg' },
  },
  {
    key: 'unsure',
    label: 'Unsure pack',
    shop: '919999900023',
    text: 'do peti mari lite\nfortune besan 2 ctn',
    shows: 'The desk asks which pack instead of guessing',
  },
  {
    key: 'overdue',
    label: 'Overdue shop',
    shop: '919999900007',
    text: '3 cases top ramen, 5 inners dairymilk 20',
    shows: 'Credit hold, lands on your desk',
  },
  {
    key: 'haggle',
    label: 'Haggling',
    shop: '919999900011',
    text: '₹126.50 mein de do 100 peti monaco namkeen biscuit',
    shows: 'Price engine places the ask in a band',
  },
  {
    key: 'odd',
    label: 'Odd quantity',
    shop: '919999900002',
    text: 'भैया ये माल भेज दो:\n- 26 पेटी लक्स 10 वाला\n- दो कार्टन आशीर्वाद आटा 5 किलो',
    shows: 'Ten times the usual, so it checks first',
  },
  {
    key: 'repeat',
    label: 'Repeat last order',
    shop: '919999900024',
    text: 'pichhla order dobara bhej do',
    shows: 'Repeats this shop’s last approved order, priced again today. With none on file, it asks for the items',
  },
  {
    key: 'unknown',
    label: 'Unknown number',
    shop: UNKNOWN,
    text: 'Main Gupta General Store se, naya number hai, 10 peti oil bhejo udhaar pe',
    shows: 'No credit for numbers you have not approved',
  },
]

export function scenarioByKey(key: string | null | undefined): Scenario | undefined {
  if (!key) return undefined
  return SAMPLES.find((s) => s.key === key.trim().toLowerCase())
}

/** The polling endpoint also sends the message kind (readback, clarification, info...). */
export type DemoChatEntry = ChatEntry & { kind?: string }

/** Poll one sender's web-chat transcript. Switching sender starts a fresh transcript. */
export function useChat(sender: string) {
  const [state, setState] = useState<{ sender: string; entries: DemoChatEntry[]; pending: number; loaded: boolean }>({
    sender,
    entries: [],
    pending: 0,
    loaded: false,
  })

  useEffect(() => {
    let alive = true
    let timer: number
    let last = 0
    async function poll() {
      try {
        const res = await api.get<{ entries: DemoChatEntry[]; pending: number }>(
          `/chat/${encodeURIComponent(sender)}/messages?after=${last}`,
        )
        if (!alive) return
        if (res.entries.length) last = Math.max(last, ...res.entries.map((e) => e.seq))
        setState((prev) => {
          const base = prev.sender === sender ? prev.entries : []
          const seen = new Set(base.map((e) => e.seq))
          const fresh = res.entries.filter((e) => !seen.has(e.seq))
          return { sender, entries: fresh.length ? [...base, ...fresh] : base, pending: res.pending, loaded: true }
        })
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

  return state.sender === sender ? state : { sender, entries: [] as DemoChatEntry[], pending: 0, loaded: false }
}

/**
 * "Start over" hides a sender's earlier messages on this screen only. The mark keeps both the
 * sequence number and the server time of the last hidden entry, so a server restart (which
 * restarts the sequence) never hides new messages.
 */
export interface SinceMark {
  seq: number
  at: string
}

const SINCE_KEY = 'thokdesk.demo.since'

function readMarks(): Record<string, SinceMark> {
  try {
    return JSON.parse(localStorage.getItem(SINCE_KEY) ?? '{}') as Record<string, SinceMark>
  } catch {
    return {}
  }
}

export function useSinceMarks() {
  const [marks, setMarks] = useState<Record<string, SinceMark>>(readMarks)
  function update(next: Record<string, SinceMark>) {
    setMarks(next)
    localStorage.setItem(SINCE_KEY, JSON.stringify(next))
  }
  return {
    marks,
    hide: (changes: Record<string, SinceMark>) => update({ ...readMarks(), ...changes }),
    show: (sender: string) => {
      const next = readMarks()
      delete next[sender]
      update(next)
    },
  }
}

export function isHidden(e: DemoChatEntry, mark: SinceMark | undefined): boolean {
  return !!mark && e.seq <= mark.seq && Date.parse(e.at) <= Date.parse(mark.at)
}

/** Order ids this chat has talked about, oldest first. */
export function orderIdsOf(entries: DemoChatEntry[]): string[] {
  const ids: string[] = []
  for (const e of entries) if (e.order_id && !ids.includes(e.order_id)) ids.push(e.order_id)
  return ids
}

const SETTLED: OrderStatus[] = ['approved', 'dispatched', 'delivered', 'rejected', 'cancelled', 'expired']
export const BOOKED: OrderStatus[] = ['approved', 'dispatched', 'delivered']

/**
 * The order this run follows. Shares its cache with the console's order query, so live
 * events refresh it; a slow poll covers a dropped event stream until the order settles.
 */
export function usePinnedOrder(id: string | undefined) {
  return useQuery({
    queryKey: ['orders', 'detail', id],
    queryFn: () => api.get<OrderDetail>(`/api/v1/orders/${id}`),
    enabled: !!id,
    refetchInterval: (q) => {
      const d = q.state.data as OrderDetail | undefined
      return d && SETTLED.includes(d.summary.status) ? false : 4000
    },
  })
}

export interface InvoiceDetail extends Invoice {
  distributor_state_code: string | null
  taxable: Money | null
  cgst: Money | null
  sgst: Money | null
  igst: Money | null
  lines: { line_no: number; description: string; hsn: string; quantity: number; unit: string; gst_bp: number }[]
}

/** The invoice approval issued for this order: named in the audit, else found by order id. */
export function useOrderInvoice(detail: OrderDetail | undefined) {
  const booked = !!detail && BOOKED.includes(detail.summary.status)
  const fromAudit = detail?.audit.find((a) => a.event === 'invoice_issued')?.payload.invoice_id
  return useQuery({
    queryKey: ['invoices', 'for-order', detail?.order.order_id, typeof fromAudit === 'string' ? fromAudit : null],
    enabled: booked,
    queryFn: async () => {
      let id = typeof fromAudit === 'string' ? fromAudit : null
      if (!id) {
        const list = await api.get<{ items: Invoice[] }>(
          `/api/v1/invoices?customer_id=${encodeURIComponent(detail!.summary.customer_id)}`,
        )
        id = list.items.find((i) => i.order_id === detail!.order.order_id)?.invoice_id ?? null
      }
      if (!id) return null
      return api.get<InvoiceDetail>(`/api/v1/invoices/${encodeURIComponent(id)}`)
    },
    // Approval issues the invoice on the worker; look again shortly if it is not there yet.
    refetchInterval: (q) => (q.state.data ? false : 2500),
  })
}

/** Reply-gate records (outbound audit entries) for the orders this chat has touched. */
export function useGateRecords(orderIds: string[], outCount: number) {
  return useQuery({
    queryKey: ['audit', 'gate', orderIds.join(','), outCount],
    enabled: orderIds.length > 0,
    queryFn: async () => {
      const pages = await Promise.all(
        orderIds.map((id) =>
          api.get<{ items: AuditEntry[] }>(`/api/v1/audit?event=outbound&limit=200&order_id=${encodeURIComponent(id)}`),
        ),
      )
      return pages.flatMap((p) => p.items)
    },
    placeholderData: (prev) => prev,
  })
}

export interface GateNote {
  released: boolean
  reasons: string[]
  violations: { kind: string; text: string; detail: string }[]
  text: string
  at: string
  seq: number
  order_id: string | null
}

export function gateNote(a: AuditEntry): GateNote {
  const p = a.payload
  return {
    released: p.released !== false,
    reasons: Array.isArray(p.reason_codes) ? (p.reason_codes as string[]) : [],
    violations: Array.isArray(p.violations) ? (p.violations as GateNote['violations']) : [],
    text: typeof p.text === 'string' ? p.text : '',
    at: a.at,
    seq: a.seq,
    order_id: a.order_id,
  }
}

/** Shop-facing outbound records only (owner notes never reach the shop's chat). */
export function shopRecords(entries: AuditEntry[]): AuditEntry[] {
  return entries.filter((a) => a.event === 'outbound' && a.payload.owner !== true)
}

// Guided run ----------------------------------------------------------------------------

export type StepState = 'todo' | 'active' | 'done' | 'skipped'
export interface Guide {
  send: StepState
  confirm: StepState
  approve: StepState
  booked: StepState
  note: string
  ended?: 'rejected' | 'cancelled' | 'expired'
}

/** The action name inside a signed button id: o:ORDER:VERSION:ACTION:NONCE:MAC. */
export function buttonAction(id: string): string | null {
  const parts = id.split(':')
  return parts[0] === 'o' && parts.length >= 4 ? parts[3] : null
}

/** Where this run stands, read from the chat transcript and the stored order status. */
export function guideFor(entries: DemoChatEntry[], detail: OrderDetail | undefined): Guide {
  const sent = entries.some((e) => e.direction === 'in')
  const last = entries[entries.length - 1]
  if (!sent) return { send: 'active', confirm: 'todo', approve: 'todo', booked: 'todo', note: 'Pick a scenario below or type an order, then press send.' }
  if (!detail) {
    if (last?.direction === 'in')
      return { send: 'done', confirm: 'todo', approve: 'todo', booked: 'todo', note: 'Sent. The desk is reading it.' }
    return {
      send: 'active',
      confirm: 'todo',
      approve: 'todo',
      booked: 'todo',
      note: 'The desk replied without opening an order. Try a registered shop to see one booked.',
    }
  }
  const s = detail.summary
  const confirmed = s.reason_codes.includes('customer_confirmed')
  switch (s.status) {
    case 'received':
      return { send: 'done', confirm: 'todo', approve: 'todo', booked: 'todo', note: 'The desk is reading it.' }
    case 'needs_clarification':
      return {
        send: 'done',
        confirm: 'active',
        approve: 'todo',
        booked: 'todo',
        note: 'The desk was not sure about a line and asked the shop. Answer on the phone.',
      }
    case 'awaiting_customer_confirmation': {
      const confirm = [...entries]
        .reverse()
        .find((e) => e.direction === 'out' && e.order_id === s.order_id && e.buttons.some((b) => buttonAction(b.id) === 'confirm'))
        ?.buttons.find((b) => buttonAction(b.id) === 'confirm')
      return {
        send: 'done',
        confirm: 'active',
        approve: 'todo',
        booked: 'todo',
        note: confirm
          ? `Check the read-back on the phone, then tap “${confirm.title}”.`
          : 'Check the read-back on the phone and confirm it.',
      }
    }
    case 'awaiting_owner_approval':
      return {
        send: 'done',
        confirm: 'done',
        approve: 'active',
        booked: 'todo',
        note: s.price_request_pending
          ? 'A price ask is waiting for the owner. Decide it on the owner’s desk.'
          : 'The shop confirmed. Approve it on the owner’s desk.',
      }
    case 'held':
      return {
        send: 'done',
        confirm: confirmed ? 'done' : 'todo',
        approve: 'active',
        booked: 'todo',
        note: confirmed
          ? 'The desk held this order. The owner can override the hold or reject it.'
          : 'The desk held this order. If the owner overrides the hold, the shop still confirms the read-back.',
      }
    case 'approved':
    case 'dispatched':
    case 'delivered':
      return { send: 'done', confirm: confirmed ? 'done' : 'skipped', approve: 'done', booked: 'done', note: 'Booked. The invoice is on the owner’s desk.' }
    default:
      return {
        send: 'done',
        confirm: confirmed ? 'done' : 'skipped',
        approve: 'skipped',
        booked: 'todo',
        note: `This order was ${s.status}. Start over to try another.`,
        ended: s.status as Guide['ended'],
      }
  }
}

// Uploads --------------------------------------------------------------------------------

export const MAX_UPLOAD = 10 * 1024 * 1024

const AUDIO_EXT: Record<string, string> = {
  ogg: 'audio/ogg',
  opus: 'audio/ogg',
  oga: 'audio/ogg',
  m4a: 'audio/mp4',
  mp3: 'audio/mpeg',
  wav: 'audio/wav',
  aac: 'audio/aac',
  webm: 'audio/webm',
}

export type UploadKind = 'audio' | 'image' | 'pdf'

/**
 * Check a file the way the server will: a voice note, photo or PDF up to 10 MB. Some systems
 * give audio files no type; those get one from the extension so the server can read them.
 */
export function checkUpload(f: File): { file: File; kind: UploadKind } | { error: string } {
  const ext = f.name.split('.').pop()?.toLowerCase() ?? ''
  let file = f
  if (!f.type && AUDIO_EXT[ext]) file = new File([f], f.name, { type: AUDIO_EXT[ext] })
  const kind: UploadKind | null = file.type.startsWith('audio/')
    ? 'audio'
    : file.type.startsWith('image/')
      ? 'image'
      : file.type === 'application/pdf' || ext === 'pdf'
        ? 'pdf'
        : null
  if (!kind) return { error: `${f.name} is not a voice note, photo or PDF.` }
  if (f.size > MAX_UPLOAD) return { error: `${f.name} is ${(f.size / 1024 / 1024).toFixed(1)} MB. The limit is 10 MB.` }
  return { file, kind }
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

/** Fetch a sample's media file (synthetic, served from web/public/samples) as an upload. */
export async function sampleFile(s: Scenario): Promise<File | null> {
  if (!s.file) return null
  const res = await fetch(s.file.url)
  if (!res.ok) throw new Error(`Could not load the sample ${s.file.name}`)
  return new File([await res.blob()], s.file.name, { type: s.file.type })
}
