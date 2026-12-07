import clsx from 'clsx'
import { forwardRef } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { ArrowUpRight, ChevronRight } from 'lucide-react'
import { reason, rupees, stampFor, when } from '../lib/format'
import { useDecision, useInbound } from '../lib/queries'
import type { OrderDetail, OrderLine, ViewAction, ViewLine } from '../lib/types'
import { Button, Confidence, Reasons, Stamp, StatusTag, useToast } from '../components/ui'
import { BOOKED } from './data'
import { Receipt } from './Receipt'

const UNIT_WORD: Record<string, string> = { case: 'peti', inner: 'dabba', piece: 'pc', strip: 'strip', dozen: 'darjan' }

const BASIS: Record<string, string> = {
  list_price: 'List price from this shop’s rate card',
  customer_price: 'This shop’s own agreed rate',
  slab_price: 'Quantity slab rate: the order reaches the slab',
  negotiated: 'Price agreed in negotiation',
}

const QUOTE_NOTES: Record<string, string> = {
  below_moq_standard_rate: 'Below the minimum quantity, so the standard rate applies',
  price_above_mrp: 'Capped at MRP',
}

const SOURCE: Record<string, string> = {
  rules: 'rules parser',
  llm: 'model extraction',
  merged: 'rules parser and model, merged',
}

const MATCH: Record<string, string> = {
  matched: 'matched',
  ambiguous: 'more than one pack fits',
  low_confidence: 'unsure',
  no_match: 'no match',
}

function unitWord(unit: string | null | undefined) {
  return unit ? (UNIT_WORD[unit] ?? unit) : ''
}

/** "Why this price" for one line: only fields the stored order and its view carry. */
function WhyPrice({ view, line }: { view: ViewLine; line: OrderLine | undefined }) {
  const quote = line?.quote ?? null
  const draft = line?.draft
  const qty = line?.qty_in_unit ?? view.qty
  const pieces = line?.qty_pieces ?? view.pieces
  const per = qty && pieces && Number(qty) > 0 && Number.isInteger(pieces / Number(qty)) ? pieces / Number(qty) : null
  const unit = unitWord(line?.unit ?? view.unit)
  const filled = line?.filled_pieces ?? view.filled
  const quoteNotes = (quote as { reason_codes?: string[] } | null)?.reason_codes?.filter((c) => QUOTE_NOTES[c]) ?? []
  const next = quote?.next_slab as { min_qty?: number; unit?: string; price_paise?: number } | null | undefined
  const product = view.product && view.product !== '-' ? view.product : null

  return (
    <dl className="why-list">
      {draft?.raw_text && (
        <div>
          <dt>Shop wrote</dt>
          <dd>“{draft.raw_text}”</dd>
        </div>
      )}
      {draft && (draft.product_text || draft.quantity_text) && (
        <div>
          <dt>Read as</dt>
          <dd>
            {draft.product_text}
            {draft.quantity_text && <>, {draft.quantity_text}</>}
            {SOURCE[draft.source] && <span className="why-dim"> by the {SOURCE[draft.source]}</span>}
          </dd>
        </div>
      )}
      {product && (
        <div>
          <dt>Matched pack</dt>
          <dd className="why-match">
            <span>{product}</span>
            <Confidence value={view.confidence} />
            {view.match && MATCH[view.match] && view.match !== 'matched' && <span className="why-dim">{MATCH[view.match]}</span>}
          </dd>
        </div>
      )}
      {qty && pieces !== null && pieces !== undefined && (
        <div>
          <dt>Units</dt>
          <dd className="num">
            {qty} {unit}
            {per !== null ? <> × {per} pcs</> : null} = {pieces} pcs
          </dd>
        </div>
      )}
      {filled !== null && filled !== undefined && pieces !== null && pieces !== undefined && filled < pieces && (
        <div>
          <dt>Stock</dt>
          <dd>
            <span className="num">{filled}</span> of <span className="num">{pieces}</span> pcs can go now
          </dd>
        </div>
      )}
      {quote && (
        <div>
          <dt>Unit price</dt>
          <dd>
            <span className="num">{rupees(quote.unit_price_paise)}</span> per {unitWord(view.unit_price_per || line?.unit)}
          </dd>
        </div>
      )}
      {quote?.basis && (
        <div>
          <dt>Rate source</dt>
          <dd>
            {BASIS[quote.basis] ?? quote.basis}
            {quoteNotes.map((c) => (
              <span key={c} className="why-dim">
                . {QUOTE_NOTES[c]}
              </span>
            ))}
          </dd>
        </div>
      )}
      {quote && (
        <div>
          <dt>Line total</dt>
          <dd className="num">
            {rupees(quote.unit_price_paise)} × {(quote as { qty?: number }).qty ?? qty} = {rupees(quote.line_total_paise)}
          </dd>
        </div>
      )}
      {next && typeof next.min_qty === 'number' && typeof next.price_paise === 'number' && (
        <div>
          <dt>Next slab</dt>
          <dd>
            <span className="num">{rupees(next.price_paise)}</span> per {unitWord(next.unit)} from {next.min_qty} {unitWord(next.unit)}
          </dd>
        </div>
      )}
      {!quote && <p className="why-dim">Not priced yet: the line is not settled.</p>}
    </dl>
  )
}

/** The order this run follows, kept on the owner's side from first read to booking. */
export const PinnedOrder = forwardRef<HTMLDivElement, { detail: OrderDetail }>(function PinnedOrder({ detail }, ref) {
  const { summary, view, order } = detail
  const inbound = useInbound()
  const decide = useDecision()
  const qc = useQueryClient()
  const toast = useToast()
  const booked = BOOKED.includes(summary.status)
  const sent = order.source_message_ids
    .map((id) => inbound.data?.get(id)?.text)
    .filter(Boolean)
    .join('\n')
  // The approval mark says the shop was told, so show it only once that reply passed the gate.
  const notified = detail.audit.some(
    (a) => a.event === 'outbound' && a.payload.kind === 'confirmation' && a.payload.owner !== true && a.payload.released === true,
  )
  const tone = summary.status === 'held' ? 'khata' : summary.price_request_pending ? 'haldi' : 'carbon'

  async function act(action: ViewAction) {
    try {
      const res = await decide.mutateAsync({
        orderId: summary.order_id,
        decision: action.route,
        version: summary.version,
        target: action.target,
      })
      // Show the order as the desk saved it, then pick up the audit trail behind it.
      qc.setQueryData<OrderDetail>(['orders', 'detail', summary.order_id], (old) => (old ? { ...old, ...res, audit: old.audit } : old))
      qc.invalidateQueries({ queryKey: ['orders', 'detail', summary.order_id] })
      if (action.target === 'price') {
        toast(`${action.label} for ${summary.shop_name}. The shop hears back in chat.`, 'quiet')
        return
      }
      const kind = stampFor(res.summary.status)
      toast(
        kind === 'approved'
          ? `Order ${summary.order_id} booked.`
          : kind === 'held'
            ? `Order ${summary.order_id} is on credit hold. It was not booked.`
            : kind === 'rejected'
              ? `Order ${summary.order_id} ${res.summary.status}.`
              : `Order ${summary.order_id} is now: ${res.summary.status.replace(/_/g, ' ')}.`,
        kind === 'approved' ? 'patti' : kind === 'held' ? 'khata' : 'quiet',
      )
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not send your decision', 'khata')
    }
  }

  return (
    <div ref={ref} id="pinned-order" className="pinned oslip" tabIndex={-1} aria-label={`Your order ${summary.order_id}`}>
      <article className={clsx('slip', `slip-${tone}`)}>
        <header className="oslip-head">
          <div>
            <h3>{summary.shop_name ?? summary.customer_id}</h3>
            <p className="oslip-sub">
              {summary.area}, {when(summary.updated_at)}
            </p>
          </div>
          <div className="oslip-aside">
            <span className="oslip-no">{summary.order_id}</span>
            <StatusTag status={summary.status} />
          </div>
        </header>

        {sent && (
          <div className="oslip-said">
            <blockquote>{sent}</blockquote>
          </div>
        )}

        <ol className="pin-lines">
          {view.lines.map((l) => {
            const line = order.lines.find((x) => x.line_no === l.no)
            return (
              <li key={l.no} className={clsx(l.status !== 'ok' && 'is-flagged')}>
                <div className="pin-row">
                  <span className="ol-product">{l.product && l.product !== '-' ? l.product.replace(/\s\([^)]*\)$/, '') : <em>Not matched</em>}</span>
                  <span className="ol-qty num">
                    {l.qty} {unitWord(l.unit)}
                  </span>
                  <span className="ol-total num">{l.total && l.total !== '-' ? l.total : '—'}</span>
                </div>
                {l.status !== 'ok' && (
                  <span className="ol-why">
                    {l.reasons
                      .filter((r) => !/list_price|matched_high/.test(r))
                      .map(reason)
                      .join(', ')}
                  </span>
                )}
                <details className="why">
                  <summary>
                    <ChevronRight aria-hidden />
                    Why this price
                  </summary>
                  <WhyPrice view={l} line={line} />
                </details>
              </li>
            )
          })}
        </ol>

        {view.negotiation && (
          <div className={clsx('oslip-nego', view.negotiation.needs_owner === true && 'needs')}>
            <strong>Price ask, round {String(view.negotiation.round)}</strong>
            <span>
              Shop asked {String(view.negotiation.asked)} for {String(view.negotiation.qty)}. List is {String(view.negotiation.reference)}
              {view.negotiation.counter !== '-' && <>, desk countered {String(view.negotiation.counter)}</>}.
            </span>
          </div>
        )}

        <footer className="oslip-foot">
          <div className="oslip-total">
            <span>
              Subtotal, {summary.line_count} {summary.line_count === 1 ? 'line' : 'lines'}
            </span>
            <strong className="num">{summary.subtotal.display}</strong>
          </div>
          <Reasons codes={summary.reason_codes} skip={['customer_confirmed']} />
          {!booked && (
            <div className="oslip-actions">
              {view.actions.map((a) => (
                <Button
                  key={a.token}
                  size="md"
                  variant={a.route === 'approve' ? 'approve' : 'quiet'}
                  onClick={() => act(a)}
                  busy={decide.isPending && decide.variables?.decision === a.route && decide.variables?.target === a.target}
                  disabled={decide.isPending}
                >
                  {a.label}
                </Button>
              ))}
              {view.actions.length === 0 && <span className="pin-wait">{waitingText(summary.status)}</span>}
              <Link className="oslip-open" to={`/console/orders/${summary.order_id}`}>
                Open in console <ArrowUpRight aria-hidden />
              </Link>
            </div>
          )}
        </footer>

        {booked && (
          <>
            {notified && (
              <div className="pin-stamp">
                <Stamp kind="approved" channel={summary.channel} />
              </div>
            )}
            <Receipt detail={detail} />
          </>
        )}
      </article>
    </div>
  )
})

function waitingText(status: string): string {
  switch (status) {
    case 'needs_clarification':
      return 'Waiting for the shop to answer the desk’s question.'
    case 'awaiting_customer_confirmation':
      return 'Waiting for the shop to confirm the read-back.'
    case 'received':
      return 'The desk is still reading it.'
    case 'rejected':
    case 'cancelled':
    case 'expired':
      return `Closed: ${status}.`
    default:
      return 'Nothing for the owner to do yet.'
  }
}
