import { useMeta, useStats } from '../lib/queries'

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

const SIE = 'With SIE retrieval'
const BASE = 'Fuzzy and phonetic only'

// Every figure comes from eval/runs/default-test.md and no_sie-test.md (held-out test split).
const ROWS: { label: string; sie: string; base: string; strong?: boolean }[] = [
  { label: 'Order messages with the right action', sie: '95.9%', base: '94.5%', strong: true },
  { label: 'Committed drafts that should have asked', sie: '2 of 38', base: '2 of 37' },
  { label: 'Credit holds missed', sie: '0 of 11', base: '0 of 11', strong: true },
  { label: 'Product lines accepted without asking', sie: '60.2%', base: '57.0%' },
  { label: 'Counter-offers below floor or above MRP', sie: '0 / 0', base: '0 / 0', strong: true },
  { label: 'Unsafe replies released by the gate', sie: '1 of 27', base: '1 of 27' },
  { label: 'Safe replies stopped by the gate', sie: '6 of 33', base: '6 of 33' },
]

export function Results() {
  return (
    <section className="ld-section" id="results" aria-labelledby="results-title">
      <div className="ld-head">
        <h2 id="results-title">Measured, misses included.</h2>
        <p>
          A frozen, labelled, synthetic test split: 73 order messages, 186 product mentions, 29 price asks and 60 outgoing replies. All tuning
          happened on a separate dev split; the test split has now been scored twice. Scores are draft decisions, before the shop and owner
          confirm. The misses are listed with the wins.
        </p>
      </div>

      <div className="rs-grid">
        <div className="rs-table-wrap">
          <table className="rs-table">
            <caption className="sr-only">Held-out test split, with and without SIE retrieval and reranking</caption>
            <thead>
              <tr>
                <th scope="col">Held-out test split</th>
                <th scope="col">{SIE} and reranking</th>
                <th scope="col">{BASE}</th>
              </tr>
            </thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r.label}>
                  <th scope="row">{r.label}</th>
                  <td className={r.strong ? 'is-strong' : undefined} data-arm={SIE}>
                    {r.sie}
                  </td>
                  <td data-arm={BASE}>{r.base}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <aside className="rs-misses" aria-labelledby="misses-title">
          <h3 id="misses-title">Where it fails</h3>
          <ul>
            <li>
              <strong>2 of 38 committed drafts should have asked</strong> (95% upper bound 15.7%). Both were bare brand names with several pack sizes that scored
              above the line. That is why every order still waits for the owner.
            </li>
            <li>
              <strong>The checker over-blocks.</strong> 6 of 33 safe replies were stopped. It fails closed by design: the owner sees them instead of the
              shop.
            </li>
            <li>
              <strong>One abusive English message</strong> got past both the checker and the guard model.
            </li>
            <li>
              <strong>Not scored on this split:</strong> voice notes, photos, PDFs, edits and multi-turn clarification. They are covered by the
              scripted replay below, not measured for accuracy.
            </li>
          </ul>
          <a href={`${REPO}/blob/main/eval/runs/default-test.md`} className="ld-link">
            Read the full run
          </a>
        </aside>
      </div>

      <div className="rs-replay">
        <p className="rs-replay-figs">
          <strong className="num">32/32</strong> conversations
          <span aria-hidden> · </span>
          <strong className="num">120/120</strong> labelled steps
        </p>
        <p>
          Offline replay of voice, chit, PDF, clarification, owner edit, rejection, credit-hold and stale-button conversations. Voice and OCR
          use <strong>scripted readings</strong>, so this checks order states, signed buttons, replies and invoices, not transcription or OCR
          accuracy.{' '}
          <a href={`${REPO}/blob/main/eval/runs/scenarios-fake.md`} className="ld-link">
            Scenario report
          </a>
        </p>
      </div>
      <LiveTiming />
    </section>
  )
}

const LIVE_DAYS = 7

/** Measured on the live desk (SIE and Sarvam), only when there is something measured. */
function LiveTiming() {
  const meta = useMeta()
  const stats = useStats(LIVE_DAYS)
  const models = stats.data?.models
  if (meta.data?.mode !== 'live' || !models || models.readback_seconds.n === 0) return null
  const rb = models.readback_seconds
  const sie = models.sie_calls_per_order
  return (
    <div className="rs-replay rs-live">
      <p className="rs-replay-figs">
        <strong className="num">{rb.median}s</strong> median
        <span aria-hidden> · </span>
        <strong className="num">{rb.p95}s</strong> 95th percentile
      </p>
      <p>
        Live desk, last {LIVE_DAYS} days: server time from a shop’s message to its read-back, over{' '}
        <span className="num">{rb.n}</span> {rb.n === 1 ? 'message' : 'messages'}, with every model call timed.
        {sie.n > 0 && (
          <>
            {' '}
            A median order used <span className="num">{sie.median}</span> SIE model calls (
            <span className="num">{sie.n}</span> {sie.n === 1 ? 'order' : 'orders'}).
          </>
        )}{' '}
        {models.cost_per_order === null ? (
          <span className="rs-cost-unset">No cost per order is shown: SIE returns no billed units, and no per-call price is configured.</span>
        ) : (
          <span className="rs-cost-set">
            Cost per order:{' '}
            <strong className="num">
              <span title={models.cost_per_order.basis}>${models.cost_per_order.estimate_usd.toFixed(4)}</span>
            </strong>{' '}
            estimate ({<span className="num">{models.cost_per_order.orders}</span>}{' '}
            {models.cost_per_order.orders === 1 ? 'order' : 'orders'}).{' '}
            <small>{models.cost_per_order.basis}</small>
          </span>
        )}
      </p>
    </div>
  )
}
