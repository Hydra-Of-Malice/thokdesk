import clsx from 'clsx'

/** ThokDesk mark: an ink tile with थो, and the name set in Geist. */
export function Wordmark({ light, className }: { light?: boolean; className?: string }) {
  return (
    <span className={clsx('wordmark', light && 'wordmark-light', className)}>
      <span className="wordmark-tile" aria-hidden>
        थो
      </span>
      <span className="wordmark-name">ThokDesk</span>
    </span>
  )
}
