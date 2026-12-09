import clsx from 'clsx'

export type Role = 'buyer' | 'seller'

const STEPS: { role: Role; title: string; text: string }[] = [
  { role: 'buyer', title: 'Pick a shop', text: 'Say hi on WhatsApp, tap Buyer and choose one of five demo shops.' },
  { role: 'buyer', title: 'Send the list', text: 'Item numbers, your own words, a Hindi voice note or a photo of a chit.' },
  { role: 'buyer', title: 'Check the read-back', text: 'The desk prices every line with its engine and asks you to tap Yes.' },
  { role: 'seller', title: 'Approve or reject', text: 'The seller enters the demo code and decides the order here or on WhatsApp.' },
  { role: 'buyer', title: 'Hear back', text: 'The answer reaches the buyer on WhatsApp: booked, on credit hold or rejected.' },
]

/** The whole buyer-to-seller loop, with the current role's steps marked. */
export function Workflow({ role }: { role: Role }) {
  return (
    <ol className="mk-flow" aria-label="How one demo order moves">
      {STEPS.map((s, i) => (
        <li key={s.title} className={clsx('mk-flow-step', s.role === role && 'is-mine')}>
          <span className="mk-flow-no num">{i + 1}</span>
          <span className="mk-flow-who">{s.role === 'buyer' ? 'Buyer' : 'Seller'}</span>
          <strong>{s.title}</strong>
          <span>{s.text}</span>
        </li>
      ))}
    </ol>
  )
}
