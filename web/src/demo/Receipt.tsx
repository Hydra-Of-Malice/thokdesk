import { Link } from 'react-router-dom'
import { ArrowUpRight } from 'lucide-react'
import { day, time } from '../lib/format'
import type { Money, OrderDetail } from '../lib/types'
import { Loading } from '../components/ui'
import { useOrderInvoice } from './data'

function shown(m: Money | null | undefined): m is Money {
  return !!m && m.paise !== null && m.paise !== 0
}

/** What booking produced: the GST invoice and the audit entry for the owner's tap. */
export function Receipt({ detail }: { detail: OrderDetail }) {
  const invoice = useOrderInvoice(detail)
  const approval = [...detail.audit].reverse().find((a) => a.event === 'owner_approved')
  const issued = detail.audit.find((a) => a.event === 'invoice_issued')
  const inv = invoice.data
  const interState = inv && inv.distributor_state_code && inv.gst_state_code && inv.distributor_state_code !== inv.gst_state_code

  return (
    <section className="receipt" aria-label="Booking receipt">
      <header className="receipt-head">
        <h4>Booking receipt</h4>
        <Link className="oslip-open" to={`/console/orders/${detail.order.order_id}`}>
          Open in console <ArrowUpRight aria-hidden />
        </Link>
      </header>

      {invoice.isLoading || (invoice.data === null && invoice.isFetching) ? (
        <Loading label="Finding the invoice" />
      ) : inv ? (
        <dl className="receipt-grid">
          <div>
            <dt>Invoice</dt>
            <dd className="num">{inv.invoice_id}</dd>
          </div>
          <div>
            <dt>Issued, due</dt>
            <dd>
              {day(inv.issued_on)}, due {day(inv.due_on)}
            </dd>
          </div>
          {shown(inv.taxable) && (
            <div>
              <dt>Taxable value</dt>
              <dd className="num">{inv.taxable.display}</dd>
            </div>
          )}
          {shown(inv.cgst) && (
            <div>
              <dt>CGST</dt>
              <dd className="num">{inv.cgst.display}</dd>
            </div>
          )}
          {shown(inv.sgst) && (
            <div>
              <dt>SGST</dt>
              <dd className="num">{inv.sgst.display}</dd>
            </div>
          )}
          {shown(inv.igst) && (
            <div>
              <dt>IGST</dt>
              <dd className="num">{inv.igst.display}</dd>
            </div>
          )}
          <div className="receipt-total">
            <dt>Invoice total</dt>
            <dd className="num">{inv.total.display}</dd>
          </div>
          {inv.gst_state_code && inv.distributor_state_code && (
            <p className="receipt-note">
              Shop in state code {inv.gst_state_code}, distributor in {inv.distributor_state_code}:{' '}
              {interState ? 'inter-state, so IGST.' : 'same state, so CGST and SGST.'}
            </p>
          )}
        </dl>
      ) : (
        <p className="receipt-note">No invoice was found for this order yet.</p>
      )}

      {(approval || issued) && (
        <ol className="receipt-audit" aria-label="Audit entries">
          {approval && (
            <li>
              <span className="num">#{approval.seq}</span>
              <span>
                Owner approved
                {typeof approval.payload.via === 'string' && <> via {approval.payload.via}</>}
                {typeof approval.payload.version === 'number' && <>, order version {approval.payload.version}</>}
              </span>
              <time className="num">{time(approval.at)}</time>
            </li>
          )}
          {issued && (
            <li>
              <span className="num">#{issued.seq}</span>
              <span>Invoice issued{typeof issued.payload.invoice_id === 'string' && <> as {issued.payload.invoice_id}</>}</span>
              <time className="num">{time(issued.at)}</time>
            </li>
          )}
        </ol>
      )}
    </section>
  )
}
