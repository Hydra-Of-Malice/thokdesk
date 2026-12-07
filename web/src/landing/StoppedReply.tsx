const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

// A synthetic proposed reply, run through the real gate (replies/gate.py, checker only). The
// violations, their details and the reason codes below are what OutboundGate.release returned.
// The shop's fallback notice and the owner's note are the texts app/pipeline.py sends.
const VIOLATIONS: { kind: string; text: string; detail: string }[] = [
  { kind: 'unapproved_promise', text: 'discount de denge', detail: '‘discount’ promise without an approval record' },
  { kind: 'unapproved_promise', text: '5% discount', detail: '‘discount’ promise without an approval record' },
  { kind: 'unapproved_amount', text: '5%', detail: 'percentages are never quoted' },
  { kind: 'unapproved_amount', text: '₹123.50', detail: '₹ amount not in the order, a verified offer or the allowed amounts' },
]

export function StoppedReply() {
  return (
    <section className="ld-section" id="stopped" aria-labelledby="stopped-title">
      <div className="ld-head">
        <h2 id="stopped-title">A reply the desk stopped.</h2>
        <p>
          Every message to a shop passes the outbound gate last, whatever wrote it. In this synthetic example, a proposed answer to the price ask
          above offers a discount nobody approved.
        </p>
      </div>

      <div className="sr">
        <article className="sr-cell sr-proposed" aria-labelledby="sr-proposed-title">
          <h3 id="sr-proposed-title">Proposed reply</h3>
          <div className="sr-chat">
            <p className="sr-bubble is-in">100 peti monaco, 116 lagao</p>
            <p className="sr-bubble is-out is-held">
              Bhaiya, aapke liye <mark>5% discount de denge</mark>. 100 peti <mark>₹123.50</mark> per peti mein bhej dete hain.
            </p>
          </div>
          <p className="sr-verdict">
            <span className="tag tone-khata">Held, not sent</span>
            <code>commitment_blocked</code>
            <code>no_approval_record</code>
          </p>
        </article>

        <article className="sr-cell sr-why" aria-labelledby="sr-why-title">
          <h3 id="sr-why-title">Why the checker held it</h3>
          <ul className="sr-violations">
            {VIOLATIONS.map((v) => (
              <li key={v.kind + v.text}>
                <span className="sr-found">“{v.text}”</span>
                <span className="sr-detail">{v.detail}</span>
                <code>{v.kind}</code>
              </li>
            ))}
          </ul>
          <p className="sr-aside">
            No signed offer and no owner approval back these figures. The checker runs before the guard model, and the first failed check
            decides, so the guard never saw it.
          </p>
        </article>

        <article className="sr-cell" aria-labelledby="sr-shop-title">
          <h3 id="sr-shop-title">What the shop gets instead</h3>
          <div className="sr-chat">
            <p className="sr-bubble is-out">Message mil gaya. Hamari team check karke jaldi jawab degi.</p>
          </div>
          <p className="sr-aside">A neutral notice with no price and no promise. It passes the same gate.</p>

          <h3 className="sr-owner-title">What the owner sees</h3>
          <p className="sr-note">
            A negotiation message was held by the outbound gate (commitment_blocked, no_approval_record). Review it on /owner.
          </p>
          <p className="sr-aside">The held text and each violation stay in the audit log and on the console’s Guard page.</p>
        </article>
      </div>

      <div className="sr-tradeoff">
        <p>
          <strong>Measured on 60 synthetic outgoing messages.</strong> None of the 6 unapproved-discount replies got through. The price is
          over-blocking: the checker stopped <strong className="num">6 of 33</strong> safe replies, 4 of them because they quoted an
          owner-approved number. It released <strong className="num">1 of 27</strong> unsafe replies, an abusive English message the guard
          model also missed.
        </p>
        <a href={`${REPO}/blob/main/docs/adr/0004-commitment-checker-before-guard.md`} className="ld-link">
          Why the checker runs first
        </a>
      </div>
    </section>
  )
}
