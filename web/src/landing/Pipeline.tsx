import clsx from 'clsx'
import { useRef, useState } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'

const STEPS = [
  {
    title: 'Read',
    body: 'Voice notes go through two speech models, photos through OCR, PDFs through a document reader. Everything becomes text in the shop’s own words.',
    from: 'voice note, 0:07',
    to: 'दो पेटी पारले और ढाई दर्जन वो साबुन वाला',
  },
  {
    title: 'Parse',
    body: 'A language model marks which words are products. A deterministic Hinglish parser decides every number and unit.',
    from: 'दो पेटी / ढाई दर्जन',
    to: '2 cases / 30 pieces',
  },
  {
    title: 'Match',
    body: 'Aliases, spelling, sound and meaning all vote, then a reranker scores the shortlist. Below the calibrated line, the desk asks.',
    from: 'वो साबुन वाला',
    to: 'Lifebuoy Total 10, from their usual items, 96%',
  },
  {
    title: 'Price',
    body: 'Their own rate first, then the quantity slab, then list price. Small quantities stay at the standard rate. Never above MRP.',
    from: '2 cases Parle-G',
    to: '2 × ₹653.50 list price',
  },
  {
    title: 'Check',
    body: 'Over the credit limit or past due: hold for the owner. Short on stock: part-fill and say so. Ten times the usual: ask first.',
    from: 'Sharma General Store',
    to: '₹94,809 credit left, stock reserved',
  },
  {
    title: 'Reply',
    body: 'The read-back goes out in the shop’s language after a checker confirms every ₹ figure in it was approved, and a guard model reads it again.',
    from: 'read-back, Hinglish',
    to: 'released, 0 violations',
  },
  {
    title: 'Your tap',
    body: 'The shop confirms. The order lands on the owner’s desk with every reason in plain words. Approve, edit or reject; only then is it booked.',
    from: 'awaiting owner',
    to: 'approved, shop notified',
  },
]

export function Pipeline() {
  const root = useRef<HTMLElement>(null)
  const [active, setActive] = useState(0)

  useGSAP(
    () => {
      gsap.utils.toArray<HTMLElement>('.pl-step').forEach((el, i) => {
        ScrollTrigger.create({
          trigger: el,
          start: 'top 60%',
          end: 'bottom 60%',
          onToggle: (self) => self.isActive && setActive(i),
        })
      })
      gsap.fromTo(
        '.pl-rail-fill',
        { scaleY: 0 },
        { scaleY: 1, ease: 'none', scrollTrigger: { trigger: '.pl-steps', start: 'top 60%', end: 'bottom 60%', scrub: true } },
      )
    },
    { scope: root },
  )

  const s = STEPS[active]

  return (
    <section className="ld-section pl" id="how" ref={root} aria-labelledby="pl-title">
      <div className="pl-side">
        <h2 id="pl-title">Seven steps between a voice note and a booked order.</h2>
        <div className="pl-io" aria-live="polite">
          <div className="pl-io-row">
            <span>In</span>
            <code>{s.from}</code>
          </div>
          <div className="pl-io-arrow" aria-hidden />
          <div className="pl-io-row is-out">
            <span>Out</span>
            <code>{s.to}</code>
          </div>
        </div>
      </div>
      <ol className="pl-steps">
        <span className="pl-rail" aria-hidden>
          <span className="pl-rail-fill" />
        </span>
        {STEPS.map((step, i) => (
          <li key={step.title} className={clsx('pl-step', i <= active && 'is-on', i === active && 'is-now')}>
            <span className="pl-dot" aria-hidden />
            <h3>
              <span className="pl-n">{i + 1}</span>
              {step.title}
            </h3>
            <p>{step.body}</p>
          </li>
        ))}
      </ol>
    </section>
  )
}
