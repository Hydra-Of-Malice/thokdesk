import clsx from 'clsx'
import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { gsap } from 'gsap'
import type { StampKind, Tone } from '../lib/format'
import { STATUS_LABEL, STATUS_TONE, reason, reasonTone } from '../lib/format'
import type { OrderStatus } from '../lib/types'
import './ui.css'

export function Tag({ tone = 'quiet', children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={clsx('tag', `tone-${tone}`)} title={title}>
      {children}
    </span>
  )
}

export function StatusTag({ status }: { status: OrderStatus }) {
  return (
    <span className={clsx('status', `tone-${STATUS_TONE[status]}`)}>
      <i aria-hidden />
      {STATUS_LABEL[status]}
    </span>
  )
}

export function Reasons({ codes, skip = [] }: { codes: string[]; skip?: string[] }) {
  const shown = codes.filter((c) => !skip.includes(c))
  if (!shown.length) return null
  return (
    <span className="reasons">
      {shown.map((c) => (
        <Tag key={c} tone={reasonTone(c)}>
          {reason(c)}
        </Tag>
      ))}
    </span>
  )
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'approve' | 'danger' | 'ghost' | 'quiet'
  size?: 'sm' | 'md' | 'lg'
  busy?: boolean
}

export function Button({ variant = 'quiet', size = 'md', busy, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      className={clsx('btn', `btn-${variant}`, `btn-${size}`, busy && 'is-busy', className)}
      disabled={disabled || busy}
      {...rest}
    >
      {children}
    </button>
  )
}

export function PageHeader({ title, lead, children }: { title: ReactNode; lead?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {lead && <p className="page-lead">{lead}</p>}
      </div>
      {children && <div className="page-tools">{children}</div>}
    </header>
  )
}

export function Panel({
  title,
  aside,
  children,
  className,
  flush,
}: {
  title?: ReactNode
  aside?: ReactNode
  children: ReactNode
  className?: string
  flush?: boolean
}) {
  return (
    <section className={clsx('panel', flush && 'panel-flush', className)}>
      {(title || aside) && (
        <header className="panel-head">
          {title && <h2>{title}</h2>}
          {aside}
        </header>
      )}
      {children}
    </section>
  )
}

/** A carbon bill slip: perforated top edge, slip number, faint ruled body. */
export function Slip({
  number,
  children,
  className,
  tone,
}: {
  number?: ReactNode
  children: ReactNode
  className?: string
  tone?: Tone
}) {
  return (
    <article className={clsx('slip', tone && `slip-${tone}`, className)}>
      <div className="slip-perf" aria-hidden />
      {number && <div className="slip-no">{number}</div>}
      {children}
    </article>
  )
}

/** The approval mark that lands when the owner decides. */
const STAMP_TEXT: Record<StampKind, string> = {
  approved: 'Booked',
  held: 'Credit hold',
  rejected: 'Rejected',
  pending: 'Sent to the desk',
}

function stampNote(kind: StampKind, channel?: string): string {
  const where = channel === 'whatsapp' ? 'on WhatsApp' : 'in chat'
  if (kind === 'approved') return `Shop notified ${where}`
  if (kind === 'held') return 'Credit recheck failed, not booked'
  if (kind === 'rejected') return `Shop told ${where}`
  return 'Still booking, check the order'
}

export function Stamp({ kind, channel, play = true }: { kind: StampKind; channel?: string; play?: boolean }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!play || !ref.current) return
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (reduce) return
    gsap.fromTo(
      ref.current,
      { scale: 0.6, opacity: 0, y: 8, filter: 'blur(6px)' },
      { scale: 1, opacity: 1, y: 0, filter: 'blur(0px)', duration: 0.5, ease: 'expo.out' },
    )
    gsap.fromTo(
      ref.current.querySelector('path'),
      { strokeDashoffset: 24 },
      { strokeDashoffset: 0, duration: 0.45, delay: 0.15, ease: 'power2.out' },
    )
  }, [kind, play])
  const path =
    kind === 'approved'
      ? 'M3.5 8.5l3 3 6-7'
      : kind === 'rejected'
        ? 'M4.5 4.5l7 7M11.5 4.5l-7 7'
        : kind === 'held'
          ? 'M8 4.5v4M8 11.5v0.01'
          : 'M4 8h8'
  return (
    <div ref={ref} className={clsx('stamp', `stamp-${kind}`)} role="img" aria-label={`${STAMP_TEXT[kind]}. ${stampNote(kind, channel)}`}>
      <span className="stamp-icon">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
          <path d={path} strokeDasharray="24" />
        </svg>
      </span>
      <span className="stamp-text">
        <span className="stamp-hi">{STAMP_TEXT[kind]}</span>
        <span className="stamp-en">{stampNote(kind, channel)}</span>
      </span>
    </div>
  )
}

export function Meter({ value, max, tone = 'carbon', label }: { value: number; max: number; tone?: Tone; label?: string }) {
  const p = max > 0 ? Math.max(0, Math.min(1, value / max)) : 0
  return (
    <div className={clsx('meter', `tone-${tone}`)} role="meter" aria-valuenow={value} aria-valuemin={0} aria-valuemax={max} aria-label={label}>
      <span style={{ width: `${p * 100}%` }} />
    </div>
  )
}

export function Confidence({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return <span className="conf conf-none">—</span>
  const tone = value >= 90 ? 'patti' : value >= 60 ? 'haldi' : 'khata'
  return (
    <span className={clsx('conf', `tone-${tone}`)} title={`Match confidence ${value}%`}>
      <span className="conf-bar" aria-hidden>
        <span style={{ width: `${value}%` }} />
      </span>
      {value}%
    </span>
  )
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <span className="empty-mark" aria-hidden>
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round">
          <rect x="2.5" y="2.5" width="11" height="11" rx="2" />
          <path d="M5.5 6.5h5M5.5 9.5h3" />
        </svg>
      </span>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  )
}

export function Loading({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="loading" role="status">
      <span className="loading-bar" />
      <span className="sr-only">{label}</span>
    </div>
  )
}

export function ErrorNote({ error, retry }: { error: unknown; retry?: () => void }) {
  const message = error instanceof Error ? error.message : 'The server did not answer.'
  return (
    <div className="error-note" role="alert">
      <strong>Could not load this.</strong> {message}
      {retry && (
        <Button size="sm" variant="ghost" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  )
}

export function Tabs<T extends string>({
  value,
  onChange,
  options,
}: {
  value: T
  onChange: (v: T) => void
  options: { value: T; label: ReactNode }[]
}) {
  return (
    <div className="tabs" role="tablist">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="tab"
          aria-selected={value === o.value}
          className={clsx('tab', value === o.value && 'is-on')}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function Bars({
  data,
  height = 120,
  label,
}: {
  data: { key: string; value: number; label: string; hint?: string }[]
  height?: number
  label: string
}) {
  const max = Math.max(1, ...data.map((d) => d.value))
  return (
    <div className="bars" style={{ height }} role="img" aria-label={label}>
      {data.map((d) => (
        <div key={d.key} className="bar" title={`${d.label}: ${d.hint ?? d.value}`}>
          <span style={{ height: `${(d.value / max) * 100}%` }} className={d.value ? '' : 'is-zero'} />
        </div>
      ))}
    </div>
  )
}

// Toasts ----------------------------------------------------------------------------------

type ToastItem = { id: number; text: string; tone: Tone }
const ToastContext = createContext<(text: string, tone?: Tone) => void>(() => {})

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const push = useCallback((text: string, tone: Tone = 'carbon') => {
    const id = Date.now() + Math.random()
    setItems((xs) => [...xs, { id, text, tone }])
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 4200)
  }, [])
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div className="toasts" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={clsx('toast', `tone-${t.tone}`)}>
            {t.text}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  return useContext(ToastContext)
}
