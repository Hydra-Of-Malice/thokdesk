import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api, streamEvents } from './api'
import type { AuditEntry } from './types'

interface LiveState {
  connected: boolean
  feed: AuditEntry[]
}

const LiveContext = createContext<LiveState>({ connected: false, feed: [] })

/**
 * One server-sent event stream for the whole console. Each audit entry refreshes the
 * queries it can affect, so every page stays current without polling.
 */
export function LiveProvider({ children, enabled = true }: { children: ReactNode; enabled?: boolean }) {
  const qc = useQueryClient()
  const [connected, setConnected] = useState(false)
  const [feed, setFeed] = useState<AuditEntry[]>([])
  const pending = useRef<Set<string>>(new Set())
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => {
    if (!enabled) return
    const ctrl = new AbortController()
    let seeded = false
    const flush = () => {
      for (const key of pending.current) qc.invalidateQueries({ queryKey: [key] })
      pending.current.clear()
      timer.current = undefined
    }
    streamEvents(
      (event, data) => {
        if (event === 'ready' && !seeded) {
          // Fill the feed with the latest entries so it is not empty on first load.
          seeded = true
          const head = Number((data as { after?: number }).after ?? 0)
          api
            .get<{ items: AuditEntry[] }>(`/api/v1/audit?after=${Math.max(0, head - 20)}&limit=20`)
            .then((r) => setFeed((xs) => (xs.length ? xs : [...r.items].reverse())))
            .catch(() => {})
          return
        }
        if (event !== 'audit') return
        const entry = data as AuditEntry
        setFeed((xs) => [entry, ...xs].slice(0, 60))
        const keys = ['orders', 'queue', 'stats', 'audit']
        if (/stock|reserv|dispatch|receiv/.test(entry.event)) keys.push('stock', 'catalogue')
        if (/payment|invoice|claim/.test(entry.event)) keys.push('invoices', 'payments', 'claims', 'customers')
        if (/customer|alias|credit/.test(entry.event)) keys.push('customers')
        if (/outbound|blocked|gate/.test(entry.event)) keys.push('blocked')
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

  return <LiveContext.Provider value={{ connected, feed }}>{children}</LiveContext.Provider>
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
}

export function describe(entry: AuditEntry): string {
  const p = entry.payload ?? {}
  if (entry.event === 'outbound') {
    const released = p.released !== false
    return released ? `Reply ${String(p.kind ?? '').replace(/_/g, ' ')} sent` : 'Reply stopped by the gate'
  }
  if (entry.event === 'decision' && typeof p.action === 'string') return `Desk chose ${p.action}`
  return EVENT_TEXT[entry.event] ?? entry.event.replace(/_/g, ' ')
}
