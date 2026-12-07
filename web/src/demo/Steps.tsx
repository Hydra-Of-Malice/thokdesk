import clsx from 'clsx'
import { Check } from 'lucide-react'
import type { Guide, StepState } from './data'

const STEPS: { key: 'send' | 'confirm' | 'approve' | 'booked'; label: string }[] = [
  { key: 'send', label: 'Send an order' },
  { key: 'confirm', label: 'Confirm the read-back' },
  { key: 'approve', label: 'Approve as owner' },
  { key: 'booked', label: 'Booked' },
]

const STATE_TEXT: Record<StepState, string> = {
  todo: 'to do',
  active: 'now',
  done: 'done',
  skipped: 'not needed',
}

/** One guided run: each step advances on the chat transcript and the stored order status. */
export function Steps({ guide }: { guide: Guide }) {
  return (
    <div className="steps">
      <ol className="steps-list" aria-label="Guided run">
        {STEPS.map((s, i) => {
          const state = guide[s.key]
          return (
            <li key={s.key} className={clsx('step', `is-${state}`, s.key === 'booked' && 'step-end')} aria-current={state === 'active' ? 'step' : undefined}>
              <span className="step-mark" aria-hidden>
                {state === 'done' ? <Check /> : s.key === 'booked' ? <Check /> : i + 1}
              </span>
              <span className="step-label">
                {s.key === 'booked' && guide.ended ? guide.ended[0].toUpperCase() + guide.ended.slice(1) : s.label}
                <span className="sr-only">, {STATE_TEXT[state]}</span>
              </span>
            </li>
          )
        })}
      </ol>
      <p className="steps-note" aria-live="polite">
        {guide.note}
      </p>
    </div>
  )
}
