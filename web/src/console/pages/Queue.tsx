import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { OrderSlip } from '../../components/OrderSlip'
import { Empty, ErrorNote, Loading, PageHeader, Tabs } from '../../components/ui'
import { rupees } from '../../lib/format'
import { useQueue, useShowGuests } from '../../lib/queries'
import './queue.css'

type Filter = 'all' | 'approval' | 'held' | 'price'

export default function Queue() {
  const queue = useQueue()
  const [filter, setFilter] = useState<Filter>('all')
  // Focus follows an order id, not a position: when an approved order leaves the list,
  // the next key press must not land on whichever order slid into its place.
  const [focusId, setFocusId] = useState<string | null>(null)
  const refs = useRef<(HTMLDivElement | null)[]>([])

  const [guestsShown, setGuestsShown] = useShowGuests()
  const guestCount = queue.data?.items.filter((o) => o.guest).length ?? 0
  const base = useMemo(() => (queue.data?.items ?? []).filter((o) => guestsShown || !o.guest), [queue.data, guestsShown])

  const items = useMemo(() => {
    const all = base
    if (filter === 'approval') return all.filter((o) => o.status === 'awaiting_owner_approval')
    if (filter === 'held') return all.filter((o) => o.status === 'held')
    if (filter === 'price') return all.filter((o) => o.price_request_pending)
    return all
  }, [base, filter])

  const total = items.reduce((s, o) => s + (o.subtotal.paise ?? 0), 0)
  const found = items.findIndex((o) => o.order_id === focusId)
  const focus = found === -1 ? 0 : found
  const setFocus = (next: (i: number) => number) => setFocusId(items[next(focus)]?.order_id ?? null)

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement
      if (t.closest('input, textarea, select') || e.metaKey || e.ctrlKey || e.altKey) return
      if (e.key === 'j' || e.key === 'ArrowDown') {
        e.preventDefault()
        setFocus((f) => Math.min(items.length - 1, f + 1))
      } else if (e.key === 'k' || e.key === 'ArrowUp') {
        e.preventDefault()
        setFocus((f) => Math.max(0, f - 1))
      } else if ((e.key === 'a' || e.key === 'r') && !e.repeat) {
        // Only the order decision: a price ask has its own buttons and is never keyed.
        const slip = refs.current[focus]
        const btn = slip?.querySelector<HTMLButtonElement>(`button[data-action="${e.key === 'a' ? 'approve' : 'reject'}:order"]:not(:disabled)`)
        if (btn) {
          e.preventDefault()
          btn.click()
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  useEffect(() => {
    refs.current[focus]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [focus])

  const counts = {
    all: base.length,
    approval: base.filter((o) => o.status === 'awaiting_owner_approval').length,
    held: base.filter((o) => o.status === 'held').length,
    price: base.filter((o) => o.price_request_pending).length,
  }

  return (
    <>
      <PageHeader
        title="Approvals"
        lead={
          items.length
            ? `${items.length} ${items.length === 1 ? 'order waits' : 'orders wait'} for your tap, worth ${rupees(total)}. Nothing is promised to a shop until you approve.`
            : 'Orders the shops have confirmed land here for your tap.'
        }
      >
        <Tabs<Filter>
          value={filter}
          onChange={(v) => {
            setFilter(v)
            setFocusId(null)
          }}
          options={[
            { value: 'all', label: `All ${counts.all}` },
            { value: 'approval', label: `Ready ${counts.approval}` },
            { value: 'held', label: `On hold ${counts.held}` },
            { value: 'price', label: `Price asks ${counts.price}` },
          ]}
        />
        {guestCount > 0 && (
          <button type="button" className="btn btn-sm btn-ghost" aria-pressed={guestsShown} onClick={() => setGuestsShown(!guestsShown)}>
            {guestsShown ? 'Hide guest demo orders' : `Show ${guestCount} guest demo ${guestCount === 1 ? 'order' : 'orders'}`}
          </button>
        )}
      </PageHeader>

      {queue.isLoading && <Loading />}
      {queue.error && <ErrorNote error={queue.error} retry={() => queue.refetch()} />}
      {queue.data && !items.length && (
        <Empty
          title="All clear"
          action={
            <Link to="/demo" className="btn btn-primary btn-md">
              Send a test order
            </Link>
          }
        >
          No order is waiting for you. New ones appear here the moment a shop confirms its read-back.
        </Empty>
      )}

      {items.length > 0 && (
        <>
          <p className="queue-keys" aria-hidden>
            <kbd>J</kbd>
            <kbd>K</kbd> move <kbd>A</kbd> approve <kbd>R</kbd> reject
          </p>
          <div className="queue-list">
            {items.map((o, i) => (
              <OrderSlip
                key={o.order_id}
                ref={(el) => {
                  refs.current[i] = el
                }}
                summary={o}
                focused={i === focus}
              />
            ))}
          </div>
        </>
      )}
    </>
  )
}
