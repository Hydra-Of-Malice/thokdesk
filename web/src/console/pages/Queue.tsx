import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { OrderSlip } from '../../components/OrderSlip'
import { Empty, ErrorNote, Loading, PageHeader, Tabs } from '../../components/ui'
import { rupees } from '../../lib/format'
import { useQueue } from '../../lib/queries'
import './queue.css'

type Filter = 'all' | 'approval' | 'held' | 'price'

export default function Queue() {
  const queue = useQueue()
  const [filter, setFilter] = useState<Filter>('all')
  const [focus, setFocus] = useState(0)
  const refs = useRef<(HTMLDivElement | null)[]>([])

  const items = useMemo(() => {
    const all = queue.data?.items ?? []
    if (filter === 'approval') return all.filter((o) => o.status === 'awaiting_owner_approval')
    if (filter === 'held') return all.filter((o) => o.status === 'held')
    if (filter === 'price') return all.filter((o) => o.price_request_pending)
    return all
  }, [queue.data, filter])

  const total = items.reduce((s, o) => s + (o.subtotal.paise ?? 0), 0)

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
      } else if (e.key === 'a' || e.key === 'r') {
        const slip = refs.current[focus]
        const label = e.key === 'a' ? /^(Approve order|Override hold)$/ : /^Reject$/
        const btn = [...(slip?.querySelectorAll('button') ?? [])].find((b) => label.test(b.textContent ?? ''))
        btn?.click()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [items.length, focus])

  useEffect(() => {
    refs.current[focus]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }, [focus])

  const counts = {
    all: queue.data?.items.length ?? 0,
    approval: queue.data?.items.filter((o) => o.status === 'awaiting_owner_approval').length ?? 0,
    held: queue.data?.items.filter((o) => o.status === 'held').length ?? 0,
    price: queue.data?.items.filter((o) => o.price_request_pending).length ?? 0,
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
            setFocus(0)
          }}
          options={[
            { value: 'all', label: `All ${counts.all}` },
            { value: 'approval', label: `Ready ${counts.approval}` },
            { value: 'held', label: `On hold ${counts.held}` },
            { value: 'price', label: `Price asks ${counts.price}` },
          ]}
        />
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
