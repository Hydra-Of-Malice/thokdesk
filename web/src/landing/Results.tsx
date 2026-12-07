const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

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
          A frozen, labelled test split: 73 order messages, 186 product mentions, 29 price asks and 60 outgoing replies. All tuning happened on a
          separate dev split; the test split has now been scored twice. Scores are draft decisions, before the shop and owner confirm. The misses are listed with the wins.
        </p>
      </div>

      <div className="rs-grid">
        <div className="rs-table-wrap">
          <table className="rs-table">
            <thead>
              <tr>
                <th scope="col">Held-out test split</th>
                <th scope="col">With SIE retrieval and reranking</th>
                <th scope="col">No SIE retrieval or reranking</th>
              </tr>
            </thead>
            <tbody>
              {ROWS.map((r) => (
                <tr key={r.label}>
                  <th scope="row">{r.label}</th>
                  <td className={r.strong ? 'is-strong' : undefined}>{r.sie}</td>
                  <td>{r.base}</td>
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
              <strong>Not scored yet:</strong> voice notes, photos, PDFs, edits and multi-turn clarification. They are tested end to end, not measured.
            </li>
          </ul>
          <a href={`${REPO}/blob/main/eval/runs/default-test.md`} className="ld-link">
            Read the full run
          </a>
        </aside>
      </div>
    </section>
  )
}
