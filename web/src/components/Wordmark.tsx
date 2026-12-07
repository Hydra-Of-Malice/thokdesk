import clsx from 'clsx'

/** ThokDesk wordmark: a dashed stamp ring around थो, then the name in condensed Anek. */
export function Wordmark({ light, className }: { light?: boolean; className?: string }) {
  return (
    <span className={clsx('wordmark', light && 'wordmark-light', className)}>
      <svg viewBox="0 0 40 40" aria-hidden>
        <circle cx="20" cy="20" r="17" fill="none" stroke="currentColor" strokeWidth="2" strokeDasharray="3.2 2.4" opacity=".55" />
        <text x="20" y="26.5" textAnchor="middle" fontSize="17" fontWeight="760" fill="currentColor" style={{ fontFamily: 'var(--font-ui)' }}>
          थो
        </text>
      </svg>
      <span className="wordmark-name">ThokDesk</span>
    </span>
  )
}
