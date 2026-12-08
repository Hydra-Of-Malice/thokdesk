const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

// One synthetic order (the hero's voice note from Gupta Kirana Store, seed customer C002,
// Delhi, 14 credit days). Prices come from the seed price book through pricing.quotes; the GST
// split follows orders/ledger.py (tax backed out of the gross, CGST half rounded down) and
// the XML is an excerpt of exports.tally.vouchers_xml for the same invoice. Times are made up.
const TIMELINE: { at: string; what: string; event: string }[] = [
  { at: '11:38', what: 'Voice note arrives and is read into two priced lines', event: 'inbound' },
  { at: '11:38', what: 'Read-back passes the gate and goes to the shop', event: 'outbound' },
  { at: '11:39', what: 'Shop taps “Haan”; the order waits for the owner', event: 'order_awaiting_owner_approval' },
  { at: '11:42', what: 'Owner taps Approve; credit is checked again in the same step', event: 'order_approved' },
  { at: '11:42', what: 'GST invoice issued, due in 14 days', event: 'invoice_issued' },
  { at: '18:05', what: 'Clerk exports the day’s invoices for Tally', event: 'invoices_exported' },
]

const LINES = [
  { item: 'Parle-G Glucose Biscuits 65 g (₹5 pack)', qty: '2 cases × ₹653.50', hsn: '19053100', total: '1,307.00' },
  { item: 'Lifebuoy Total 10 Soap 41 g (₹10 pack)', qty: '30 pieces × ₹8.66', hsn: '34011110', total: '259.80' },
]

const XML = `<VOUCHER VCHTYPE="Sales" ACTION="Create" OBJVIEW="Invoice Voucher View">
  <DATE>20261207</DATE>
  <VOUCHERNUMBER>INV-TD-7K3P</VOUCHERNUMBER>
  <REFERENCE>TD-7K3P</REFERENCE>
  <PARTYLEDGERNAME>Gupta Kirana Store</PARTYLEDGERNAME>
  <PLACEOFSUPPLY>Delhi</PLACEOFSUPPLY>
  <ALLINVENTORYENTRIES.LIST>
    <STOCKITEMNAME>Parle-G Glucose Biscuits 65 g (₹5 pack)</STOCKITEMNAME>
    <RATE>4.32/Pcs</RATE>
    <AMOUNT>1244.76</AMOUNT>
    <BILLEDQTY>288 Pcs</BILLEDQTY>
  </ALLINVENTORYENTRIES.LIST>
  …
  <LEDGERENTRIES.LIST>
    <LEDGERNAME>Gupta Kirana Store</LEDGERNAME>
    <AMOUNT>-1566.80</AMOUNT>
  </LEDGERENTRIES.LIST>
  <LEDGERENTRIES.LIST>
    <LEDGERNAME>CGST</LEDGERNAME>
    <AMOUNT>37.30</AMOUNT>
  </LEDGERENTRIES.LIST>
  …
</VOUCHER>`

export function AfterTap() {
  return (
    <section className="ld-section" id="after" aria-labelledby="after-title">
      <div className="ld-head">
        <h2 id="after-title">After the tap: an invoice your accountant can import.</h2>
        <p>
          One synthetic order, the voice note from the top of the page, followed from the shop’s message to the GST invoice and the Tally
          file.
        </p>
      </div>

      <div className="at">
        <ol className="at-time" aria-label="Order TD-7K3P, step by step">
          {TIMELINE.map((t) => (
            <li key={t.event}>
              <time className="num">{t.at}</time>
              <span className="at-what">{t.what}</span>
              <code>{t.event}</code>
            </li>
          ))}
        </ol>

        <article className="at-inv" aria-labelledby="at-inv-title">
          <header className="at-inv-head">
            <div>
              <h3 id="at-inv-title">Tax invoice</h3>
              <span>Gupta Kirana Store · Delhi (07) · unregistered</span>
            </div>
            <code>INV-TD-7K3P</code>
          </header>
          <p className="at-inv-dates">
            Issued <span className="num">7 Dec 2026</span> · Due <span className="num">21 Dec 2026</span>
          </p>
          <ul className="at-inv-lines">
            {LINES.map((l) => (
              <li key={l.item}>
                <div>
                  <span className="at-inv-item">{l.item}</span>
                  <span className="at-inv-sub">
                    {l.qty} · HSN {l.hsn} · GST 5%
                  </span>
                </div>
                <span className="num at-amt">₹{l.total}</span>
              </li>
            ))}
          </ul>
          <dl className="at-inv-sum">
            <div>
              <dt>Taxable value</dt>
              <dd className="num">₹1,492.19</dd>
            </div>
            <div>
              <dt>CGST 2.5%</dt>
              <dd className="num">₹37.30</dd>
            </div>
            <div>
              <dt>SGST 2.5%</dt>
              <dd className="num">₹37.31</dd>
            </div>
            <div className="is-total">
              <dt>Total, as quoted</dt>
              <dd className="num">₹1,566.80</dd>
            </div>
          </dl>
        </article>

        <figure className="at-xml">
          <pre>
            <code>{XML}</code>
          </pre>
          <figcaption>
            An import file for Tally Prime (Import, then Transactions), not a live sync. By default each invoice goes into a Tally export once; the same
            invoices also export as CSV for Marg, Busy or Excel. The format follows Tally’s documented import schema and has not been checked
            against a live Tally install.
          </figcaption>
        </figure>
      </div>

      <p className="at-chain">
        Every step above is an entry in a hash-chained audit log: each entry hashes the one before it, so an edited, re-hashed or deleted
        earlier entry shows up. It is tamper-evident, not tamper-proof. Catching removed newest entries needs the head hash kept somewhere
        else.{' '}
        <a href={`${REPO}/blob/main/src/thokdesk/orders/README.md#limitations`} className="ld-link">
          Audit chain limits
        </a>
      </p>
    </section>
  )
}
