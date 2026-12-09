import clsx from 'clsx'
import { forwardRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight, FileText, Image, Mic, MessageSquareText } from 'lucide-react'
import { INPUT_LABEL, LANGUAGE_LABEL, reason, stampFor, when, type StampKind } from '../lib/format'
import { useDecision, useInbound, useOrder } from '../lib/queries'
import type { OrderSummary, ViewAction } from '../lib/types'
import { Button, Confidence, Reasons, Slip, Stamp, StatusTag, Tag, useToast } from './ui'
import { StorefrontTags } from '../console/ShopBits'
import './order-slip.css'

const KIND_ICON: Record<string, typeof Mic> = {
  voice: Mic,
  image: Image,
  pdf: FileText,
  text: MessageSquareText,
}

const UNIT_WORD: Record<string, string> = { case: 'peti', inner: 'dabba', piece: 'pc', strip: 'strip', dozen: 'darjan' }

export type Decided = StampKind | null

interface Props {
  summary: OrderSummary
  focused?: boolean
  compact?: boolean
  /** Leave out the storefront tags (the seller page already says where the order was placed). */
  plain?: boolean
  onDecided?: (id: string, kind: Decided) => void
}

/** One order waiting for the owner, drawn as a carbon bill-book slip. */
export const OrderSlip = forwardRef<HTMLDivElement, Props>(function OrderSlip(
  { summary, focused, compact, plain, onDecided },
  ref,
) {
  const detail = useOrder(summary.order_id)
  const inbound = useInbound()
  const decide = useDecision()
  const toast = useToast()
  const [decided, setDecided] = useState<Decided>(null)

  const view = detail.data?.view
  const order = detail.data?.order
  const sent = order?.source_message_ids
    .map((id) => inbound.data?.get(id)?.text)
    .filter(Boolean)
    .join('\n')
  const Icon = KIND_ICON[summary.input_kind] ?? MessageSquareText
  const held = summary.status === 'held'
  const tone = held ? 'khata' : summary.price_request_pending ? 'haldi' : 'carbon'

  async function act(action: ViewAction) {
    try {
      const res = await decide.mutateAsync({
        orderId: summary.order_id,
        decision: action.route,
        version: summary.version,
        target: action.target,
      })
      const where = summary.channel === 'whatsapp' ? 'on WhatsApp' : 'in chat'
      if (action.target === 'price') {
        toast(`${action.label} for ${summary.shop_name}. The shop hears back ${where}.`, 'quiet')
        return
      }
      // Show what the desk actually saved: an approval can still end in a credit hold.
      const kind = stampFor(res.summary.status)
      setDecided(kind)
      onDecided?.(summary.order_id, kind)
      toast(
        kind === 'approved'
          ? `Order ${summary.order_id} booked. ${summary.shop_name} gets the confirmation ${where}.`
          : kind === 'held'
            ? `Order ${summary.order_id} went on credit hold. It was not booked.`
            : kind === 'rejected'
              ? `Order ${summary.order_id} rejected.`
              : `Order ${summary.order_id}: your tap is with the desk. Open the order to see where it landed.`,
        kind === 'approved' ? 'patti' : kind === 'held' ? 'khata' : 'quiet',
      )
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not send your decision', 'khata')
    }
  }

  return (
    <div ref={ref} className={clsx('oslip', focused && 'is-focused', decided && 'is-decided', compact && 'is-compact')} tabIndex={-1}>
      <Slip tone={tone}>
        <header className="oslip-head">
          <div>
            <h3>
              {summary.shop_name ?? summary.customer_id}
              {summary.guest && (
                <>
                  {' '}
                  <Tag title="A visitor trying the desk on WhatsApp; synthetic shop">Guest</Tag>
                </>
              )}
            </h3>
            <p className="oslip-sub">
              {summary.area}, {when(summary.updated_at)}
            </p>
            {!plain && <StorefrontTags names={summary.storefronts} />}
          </div>
          <div className="oslip-aside">
            <span className="oslip-no">{summary.order_id}</span>
            <StatusTag status={summary.status} />
          </div>
        </header>

        <div className="oslip-said">
          <blockquote>{sent || view?.lines.map((l) => l.heard).join(', ') || '…'}</blockquote>
          <span className="oslip-kind" title={INPUT_LABEL[summary.input_kind]}>
            <Icon aria-hidden />
            {INPUT_LABEL[summary.input_kind] ?? summary.input_kind} in {LANGUAGE_LABEL[summary.language] ?? summary.language}
          </span>
        </div>

        {view && !compact && (
          <ol className="oslip-lines">
            {view.lines.map((l) => (
              <li key={l.no} className={clsx(l.status !== 'ok' && 'is-flagged')}>
                <span className="ol-product">{l.product?.replace(/\s\([^)]*\)$/, '') ?? <em>Not matched</em>}</span>
                <span className="ol-heard">Shop wrote: {l.heard}</span>
                <span className="ol-qty num">
                  {l.qty} {UNIT_WORD[l.unit ?? ''] ?? l.unit}
                  {l.filled !== null && l.pieces !== null && l.filled < l.pieces && (
                    <small> {l.filled}/{l.pieces} pcs</small>
                  )}
                </span>
                <span className="ol-total num">{l.total ?? '—'}</span>
                <Confidence value={l.confidence} />
                {l.status !== 'ok' && (
                  <span className="ol-why">
                    {l.reasons
                      .filter((r) => !/list_price|matched_high/.test(r))
                      .map(reason)
                      .join(', ')}
                  </span>
                )}
              </li>
            ))}
          </ol>
        )}

        {view?.negotiation && (
          <div className={clsx('oslip-nego', view.negotiation.needs_owner === true && 'needs')}>
            <strong>Price ask, round {String(view.negotiation.round)}</strong>
            <span>
              Shop asked {String(view.negotiation.asked)} for {String(view.negotiation.qty)}. List is{' '}
              {String(view.negotiation.reference)}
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
          <div className="oslip-actions">
            {view?.actions.map((a) => (
              <Button
                key={a.token}
                size="md"
                variant={a.route === 'approve' ? 'approve' : 'quiet'}
                data-action={`${a.route}:${a.target}`}
                onClick={() => act(a)}
                busy={decide.isPending && decide.variables?.decision === a.route && decide.variables?.target === a.target}
                disabled={!!decided}
              >
                {a.label}
              </Button>
            ))}
            <Link className="oslip-open" to={`/console/orders/${summary.order_id}`}>
              Open order <ArrowUpRight aria-hidden />
            </Link>
          </div>
        </footer>
        {decided && (
          <div className="oslip-stamp">
            <Stamp kind={decided} channel={summary.channel} />
          </div>
        )}
      </Slip>
    </div>
  )
})
