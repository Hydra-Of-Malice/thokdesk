import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ArrowUpRight, X } from 'lucide-react'
import { useLive } from '../lib/live'
import type { Arrival } from '../lib/live'
import { useOrder } from '../lib/queries'

const SHOW_MS = 10_000

/** "Order ready for your review", from any console page, as orders land on the desk. */
export function ReadyToasts() {
  const { arrivals, dismiss } = useLive()
  const { pathname } = useLocation()
  const shown = arrivals.filter((a) => pathname !== `/console/orders/${a.order_id}`)
  return (
    <div className="ready-toasts" aria-live="polite" aria-label="New orders">
      {shown.map((a) => (
        <ReadyToast key={a.seq} arrival={a} dismiss={dismiss} />
      ))}
    </div>
  )
}

function ReadyToast({ arrival, dismiss }: { arrival: Arrival; dismiss: (seq: number) => void }) {
  const order = useOrder(arrival.order_id)
  const [paused, setPaused] = useState(false)
  const { seq } = arrival
  useEffect(() => {
    if (paused) return
    const t = window.setTimeout(() => dismiss(seq), SHOW_MS)
    return () => window.clearTimeout(t)
  }, [paused, dismiss, seq])
  const onClose = () => dismiss(seq)

  const s = order.data?.summary
  const held = arrival.kind === 'held'
  return (
    <div
      className="ready-toast"
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
    >
      <span className={held ? 'ready-dot is-held' : 'ready-dot'} aria-hidden />
      <div className="ready-body">
        <strong>{held ? 'Order on credit hold, waiting for you' : 'Order ready for your review'}</strong>
        <span>
          {s?.shop_name ?? 'A shop'}
          {s?.subtotal.display ? `, ${s.subtotal.display}` : ''} <span className="mono">{arrival.order_id}</span>
        </span>
        <Link to={`/console/orders/${arrival.order_id}`} className="ready-link" onClick={onClose}>
          Review order <ArrowUpRight aria-hidden />
        </Link>
      </div>
      <button type="button" className="ready-close" onClick={onClose} aria-label="Dismiss">
        <X aria-hidden />
      </button>
    </div>
  )
}
