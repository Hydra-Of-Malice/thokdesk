import clsx from 'clsx'
import { useRef, useState } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useGSAP } from '@gsap/react'

const STEPS = [
  {
    title: 'Read',
    body: 'Voice notes go through two speech models, photos through OCR, PDFs through a document reader. Everything becomes text in the shop’s own words.',
    show: { label: 'Heard', value: '“दो पेटी पारले और ढाई दर्जन वो साबुन वाला”' },
  },
  {
    title: 'Understand',
    body: 'A language model marks which words are products and which are quantities. A deterministic Hinglish parser decides every number.',
    show: { label: 'Parsed', value: 'दो पेटी = 2 cases · ढाई दर्जन = 30 pieces' },
  },
  {
    title: 'Match',
    body: 'Aliases, spelling, sound-alike and meaning all vote, and a reranker scores the shortlist. Below the calibrated line, the desk asks.',
    show: { label: 'Matched', value: 'Parle-G ₹5, 98% · “wo sabun wala”: Lifebuoy, from their usual items' },
  },
  {
    title: 'Price',
    body: 'Their own rate first, then the quantity slab, then list. Below the minimum order quantity stays at the standard rate. Never above MRP.',
    show: { label: 'Priced', value: '2 peti × ₹653.50 · 30 pcs × ₹9.05' },
  },
  {
    title: 'Check',
    body: 'Over the credit limit or past due: hold. Short on stock: part-fill and say so. Ten times the usual quantity: ask before booking.',
    show: { label: 'Checked', value: '₹94,809 credit left · stock reserved' },
  },
  {
    title: 'Reply',
    body: 'The read-back goes out in the shop’s language, after a checker confirms each ₹ figure is one you approved, and a guard model reads it once more.',
    show: { label: 'Sent', value: 'Namaste ji! Aapka order #TD-7K2, ek baar check kar lijiye…' },
  },
  {
    title: 'Your tap',
    body: 'The shop confirms. The order lands on your desk with every reason in plain words. Approve, edit or reject. Only then is it booked.',
    show: { label: 'Approved', value: 'Stock reserved, invoice drafted, shop told on WhatsApp' },
  },
]

export function Pipeline() {
  const root = useRef<HTMLElement>(null)
  const [active, setActive] = useState(0)

  useGSAP(
    () => {
      const steps = gsap.utils.toArray<HTMLElement>('.pl-step')
      steps.forEach((el, i) => {
        ScrollTrigger.create({
          trigger: el,
          start: 'top 55%',
          end: 'bottom 55%',
          onToggle: (self) => self.isActive && setActive(i),
        })
      })
      gsap.fromTo(
        '.pl-progress i',
        { scaleX: 0 },
        {
          scaleX: 1,
          ease: 'none',
          scrollTrigger: { trigger: '.pl-steps', start: 'top 55%', end: 'bottom 55%', scrub: true },
        },
      )
    },
    { scope: root },
  )

  const s = STEPS[active]

  return (
    <section className="pl" id="how" ref={root} aria-labelledby="pl-title">
      <div className="pl-sticky">
        <h2 id="pl-title">From a voice note to a booked order, in seven steps.</h2>
        <div className="pl-now" aria-live="polite">
          <span className="pl-num">{String(active + 1).padStart(2, '0')}</span>
          <div className="pl-card">
            <span className="pl-label">{s.show.label}</span>
            <p className="serif">{s.show.value}</p>
          </div>
        </div>
        <div className="pl-progress" aria-hidden>
          <i />
        </div>
      </div>
      <ol className="pl-steps">
        {STEPS.map((step, i) => (
          <li key={step.title} className={clsx('pl-step', i === active && 'is-on')}>
            <span className="pl-step-n">{i + 1}</span>
            <h3>{step.title}</h3>
            <p>{step.body}</p>
          </li>
        ))}
      </ol>
    </section>
  )
}
