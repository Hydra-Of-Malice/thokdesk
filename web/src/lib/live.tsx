import { useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api, getToken } from './api'
import type { AuditEntry } from './types'

// The live stream can come straight from the API service (see api.ts for why).
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? ''
const EVENTS_BASE = (import.meta.env.VITE_EVENTS_BASE as string | undefined)?.replace(/\/$/, '') ?? API_BASE

/** Replayed arrivals older than this are not announced: they are history, not news. */
const ARRIVAL_FRESH_MS = 10 * 60_000

/** An order that just landed on the owner's desk. */
export interface Arrival {
  seq: number
  order_id: string
  kind: 'ready' | 'held'
  at: string
}

interface LiveState {
  connected: boolean
  feed: AuditEntry[]
  /** The newest audit seq this console has seen (0 until the stream says hello). */
  head: number
  arrivals: Arrival[]
  dismiss: (seq: number) => void
}

const LiveContext = createContext<LiveState>({ connected: false, feed: [], head: 0, arrivals: [], dismiss: () => {} })

/** An order that now waits for the owner: the shop confirmed, or the desk held it for credit. */
function arrivalOf(entry: AuditEntry): Arrival | null {
  if (!entry.order_id) return null
  const p = entry.payload ?? {}
  if (entry.event === 'customer_confirmed' && (p.status === undefined || p.status === 'awaiting_owner_approval'))
    return { seq: entry.seq, order_id: entry.order_id, kind: 'ready', at: entry.at }
  if (entry.event === 'decision' && p.action === 'hold')
    return { seq: entry.seq, order_id: entry.order_id, kind: 'held', at: entry.at }
  return null
}

/**
 * Server-sent events over fetch (EventSource cannot send the owner token). The cursor starts
 * at the `ready` event's head and follows every entry id, so a reconnect after a quiet spell
 * still picks up whatever arrived while the stream was down.
 */
async function follow(
  onEvent: (event: string, data: unknown, replay: boolean) => void,
  signal: AbortSignal,
  onStatus: (live: boolean) => void,
) {
  let cursor: number | null = null
  let first = true
  while (!signal.aborted) {
    try {
      const token = getToken()
      const res = await fetch(`${EVENTS_BASE}/api/v1/events${cursor !== null ? `?after=${cursor}` : ''}`, {
        headers: { Accept: 'text/event-stream', Authorization: token ? `Bearer ${token}` : 'Bearer' },
        signal,
      })
      if (!res.ok || !res.body) throw new Error(`events ${res.status}`)
      onStatus(true)
      const replay = !first
      first = false
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += value
        let cut = buffer.indexOf('\n\n')
        while (cut !== -1) {
          const block = buffer.slice(0, cut)
          buffer = buffer.slice(cut + 2)
          let event = 'message'
          let data = ''
          for (const line of block.split('\n')) {
            if (line.startsWith('event:')) event = line.slice(6).trim()
            else if (line.startsWith('data:')) data += line.slice(5).trim()
            else if (line.startsWith('id:')) {
              const id = Number(line.slice(3).trim())
              if (Number.isFinite(id)) cursor = id
            }
          }
          if (data) {
            let parsed: unknown = data
            try {
              parsed = JSON.parse(data)
            } catch {
              /* plain text event */
            }
            if (event === 'ready' && cursor === null) {
              const after = Number((parsed as { after?: number }).after)
              if (Number.isFinite(after)) cursor = after
            }
            onEvent(event, parsed, replay)
          }
          cut = buffer.indexOf('\n\n')
        }
      }
      // The server closes the stream on its own timer; pick it up again from the cursor.
      await new Promise((r) => setTimeout(r, 300))
      continue
    } catch {
      if (signal.aborted) return
    }
    onStatus(false)
    await new Promise((r) => setTimeout(r, 2000))
  }
}

/**
 * One server-sent event stream for the whole console. Each audit entry refreshes the
 * queries it can affect, so every page stays current without polling.
 */
export function LiveProvider({ children, enabled = true }: { children: ReactNode; enabled?: boolean }) {
  const qc = useQueryClient()
  const [connected, setConnected] = useState(false)
  const [feed, setFeed] = useState<AuditEntry[]>([])
  const [head, setHead] = useState(0)
  const [arrivals, setArrivals] = useState<Arrival[]>([])
  const pending = useRef<Set<string>>(new Set())
  const timer = useRef<number | undefined>(undefined)
  const seen = useRef<Set<number>>(new Set())

  const dismiss = useCallback((seq: number) => setArrivals((xs) => xs.filter((a) => a.seq !== seq)), [])

  useEffect(() => {
    if (!enabled) return
    const ctrl = new AbortController()
    let seeded = false
    const flush = () => {
      for (const key of pending.current) qc.invalidateQueries({ queryKey: [key] })
      pending.current.clear()
      timer.current = undefined
    }
    follow(
      (event, data, replay) => {
        if (event === 'ready') {
          const after = Number((data as { after?: number }).after ?? 0)
          setHead((h) => Math.max(h, after))
          if (seeded) return
          // Fill the feed with the latest entries so it is not empty on first load.
          seeded = true
          api
            .get<{ items: AuditEntry[] }>(`/api/v1/audit?after=${Math.max(0, after - 20)}&limit=20`)
            .then((r) => {
              r.items.forEach((e) => seen.current.add(e.seq))
              setFeed((xs) => (xs.length ? xs : [...r.items].reverse()))
            })
            .catch(() => {})
          return
        }
        if (event !== 'audit') return
        const entry = data as AuditEntry
        if (seen.current.has(entry.seq)) return
        seen.current.add(entry.seq)
        setHead((h) => Math.max(h, entry.seq))
        setFeed((xs) => [entry, ...xs].slice(0, 60))

        const arrival = arrivalOf(entry)
        const fresh = !replay || Date.now() - Date.parse(entry.at) < ARRIVAL_FRESH_MS
        if (arrival && fresh) setArrivals((xs) => [...xs.filter((a) => a.order_id !== arrival.order_id), arrival].slice(-4))

        const keys = ['orders', 'queue', 'stats', 'audit', 'ops']
        if (/stock|reserv|dispatch|receiv/.test(entry.event)) keys.push('stock', 'catalogue')
        if (/payment|invoice|claim/.test(entry.event)) keys.push('invoices', 'payments', 'claims', 'customers')
        if (/customer|alias|credit/.test(entry.event)) keys.push('customers')
        if (/outbound|blocked|gate|failure/.test(entry.event)) keys.push('blocked', 'failures')
        if (/replenish|draft/.test(entry.event)) keys.push('drafts')
        if (/policy|setting|kill/.test(entry.event)) keys.push('meta', 'settings')
        keys.forEach((k) => pending.current.add(k))
        if (!timer.current) timer.current = window.setTimeout(flush, 350)
      },
      ctrl.signal,
      setConnected,
    )
    return () => {
      ctrl.abort()
      window.clearTimeout(timer.current)
    }
  }, [enabled, qc])

  return <LiveContext.Provider value={{ connected, feed, head, arrivals, dismiss }}>{children}</LiveContext.Provider>
}

export function useLive() {
  return useContext(LiveContext)
}

const EVENT_TEXT: Record<string, string> = {
  inbound: 'Message arrived',
  decision: 'Desk decided',
  outbound: 'Reply sent',
  stock_reserved: 'Stock reserved',
  owner_decision: 'You decided',
  status_change: 'Status changed',
  order_saved: 'Order saved',
  invoices_seeded: 'Invoices loaded',
  extraction: 'Order read',
  button_tap: 'Button tapped',
  button_rejected: 'Old button ignored',
  customer_confirmed: 'Shop confirmed read-back',
  owner_approved: 'You approved',
  owner_rejected: 'You rejected',
  alias_taught: 'Phrase taught',
  alias_forgotten: 'Phrase removed',
  model_calls: 'Models ran',
  demo_seller_login: 'Seller signed in',
  guest_joined: 'Guest shop joined',
  guest_full: 'Guest demo full',
  invoice_issued: 'Invoice issued',
  order_expired: 'Order expired',
}

function sentence(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : text
}

export function describe(entry: AuditEntry): string {
  const p = entry.payload ?? {}
  if (entry.event === 'outbound') {
    const released = p.released !== false
    return released ? `Reply ${String(p.kind ?? '').replace(/_/g, ' ')} sent` : 'Reply stopped by the gate'
  }
  if (entry.event === 'decision' && typeof p.action === 'string') return `Desk chose ${p.action}`
  return EVENT_TEXT[entry.event] ?? sentence(entry.event.replace(/_/g, ' '))
}
