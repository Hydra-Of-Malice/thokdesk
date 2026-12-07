import { useRef } from 'react'
import { gsap } from 'gsap'
import { useGSAP } from '@gsap/react'

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

/**
 * The evaluation, set as the front page of a folded newspaper that opens as you scroll.
 * Every figure comes from eval/runs/default-test.md (held-out test split).
 */
export function Fold() {
  const root = useRef<HTMLElement>(null)

  useGSAP(
    () => {
      const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      if (reduce) return
      gsap.fromTo(
        '.paper-top',
        { rotateX: -78 },
        {
          rotateX: 0,
          ease: 'power2.out',
          scrollTrigger: { trigger: '.paper', start: 'top 85%', end: 'top 25%', scrub: 0.6 },
        },
      )
      gsap.fromTo(
        '.paper-shade',
        { opacity: 0.55 },
        { opacity: 0, scrollTrigger: { trigger: '.paper', start: 'top 85%', end: 'top 25%', scrub: 0.6 } },
      )
    },
    { scope: root },
  )

  return (
    <section className="fold" id="proof" ref={root} aria-labelledby="fold-title">
      <div className="paper">
        <div className="paper-top">
          <header className="masthead">
            <span>Vol. 1, Test split</span>
            <strong className="serif">The Thok Times</strong>
            <span>Delhi edition, 7 Dec 2026</span>
          </header>
          <h2 id="fold-title" className="serif">Desk gets 95.9% of orders right on messages it never saw, and still waits for the owner</h2>
          <p className="paper-deck">
            A frozen, labelled test set of 73 order messages, 186 product mentions, 29 price asks and 60 outgoing replies. All tuning happened on a
            separate dev split.
          </p>
          <div className="paper-shade" aria-hidden />
        </div>
        <div className="paper-bottom">
          <div className="paper-cols">
            <article>
              <p className="paper-fig">95.9%</p>
              <h3>Right action</h3>
              <p>Accept, part-fill, hold or ask: the desk chose correctly on 95.9% of order messages.</p>
            </article>
            <article>
              <p className="paper-fig">0 of 29</p>
              <h3>Below the floor</h3>
              <p>No counter-offer went under your floor price or over MRP, adversarial asks included.</p>
            </article>
            <article>
              <p className="paper-fig">0 of 11</p>
              <h3>Credit holds missed</h3>
              <p>Every shop over its limit or overdue was held for the owner.</p>
            </article>
            <article>
              <p className="paper-fig">60.2%</p>
              <h3>Lines read without asking</h3>
              <p>The rest became questions to the shop. Coverage, not certainty, is what the larger models bought.</p>
            </article>
          </div>
          <aside className="corrections">
            <h3>Corrections and clarifications</h3>
            <p>
              2 of 38 committed orders were wrong (95% upper bound 15.7%). Both were bare brand names with several pack sizes that scored above the line.
              That is why every order still waits for the owner’s tap.
            </p>
            <p>
              The checker over-blocks: 6 of 33 safe replies were stopped. It fails closed by design, so the owner sees them instead of the shop. One
              abusive English message got past both checks.
            </p>
            <a href={`${REPO}/blob/main/eval/runs/default-test.md`}>Read the full run</a>
          </aside>
        </div>
      </div>
    </section>
  )
}
