import type { OrderStatus } from './types'

const inr = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
})
const inrPaise = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const count = new Intl.NumberFormat('en-IN')

export function rupees(paise: number | null | undefined): string {
  if (paise === null || paise === undefined) return '—'
  return (paise % 100 ? inrPaise : inr).format(paise / 100)
}

export function compactRupees(paise: number): string {
  const r = paise / 100
  if (r >= 1e7) return `₹${(r / 1e7).toFixed(r >= 1e8 ? 0 : 1)} Cr`
  if (r >= 1e5) return `₹${(r / 1e5).toFixed(r >= 1e6 ? 0 : 1)} L`
  if (r >= 1e3) return `₹${(r / 1e3).toFixed(r >= 1e4 ? 0 : 1)}k`
  return rupees(paise)
}

export function n(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return count.format(value)
}

export function pct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

export function time(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
}

export function day(iso: string): string {
  return new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
}

export function when(iso: string): string {
  const d = new Date(iso)
  const diff = (Date.now() - d.getTime()) / 1000
  if (diff < 45) return 'just now'
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`
  return day(iso)
}

export function humanize(code: string): string {
  const s = code.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

export const STATUS_LABEL: Record<OrderStatus, string> = {
  received: 'Received',
  needs_clarification: 'Asking the shop',
  awaiting_customer_confirmation: 'Shop is checking',
  awaiting_owner_approval: 'Needs your tap',
  approved: 'Approved',
  dispatched: 'Dispatched',
  delivered: 'Delivered',
  held: 'On hold',
  rejected: 'Rejected',
  cancelled: 'Cancelled',
  expired: 'Expired',
}

export type Tone = 'carbon' | 'khata' | 'haldi' | 'patti' | 'quiet'

export const STATUS_TONE: Record<OrderStatus, Tone> = {
  received: 'quiet',
  needs_clarification: 'haldi',
  awaiting_customer_confirmation: 'quiet',
  awaiting_owner_approval: 'carbon',
  approved: 'patti',
  dispatched: 'patti',
  delivered: 'patti',
  held: 'khata',
  rejected: 'quiet',
  cancelled: 'quiet',
  expired: 'quiet',
}

export const LANGUAGE_LABEL: Record<string, string> = {
  hi: 'Hindi',
  'hi-Latn': 'Hinglish',
  en: 'English',
}

export const INPUT_LABEL: Record<string, string> = {
  text: 'Text',
  voice: 'Voice note',
  image: 'Photo',
  pdf: 'PDF',
  button: 'Button',
}

const REASON_LABEL: Record<string, string> = {
  matched_high_confidence: 'Sure match',
  matched_from_history: 'From their usual items',
  matched_buyer_code: 'Their item code',
  low_match_confidence: 'Unsure match',
  ambiguous_match: 'Which pack?',
  no_match: 'Not in catalogue',
  unit_missing: 'Unit missing',
  qty_missing: 'Quantity missing',
  asr_disagreement: 'Voice readings differ',
  ocr_low_confidence: 'Photo hard to read',
  qty_anomaly: 'Unusual quantity',
  out_of_stock: 'Out of stock',
  part_filled: 'Part-filled',
  credit_limit_exceeded: 'Over credit limit',
  overdue_invoice: 'Overdue bill',
  list_price: 'List price',
  customer_price: 'Shop rate',
  slab_price: 'Quantity slab',
  below_moq_standard_rate: 'Below minimum, standard rate',
  below_mov: 'Below order value',
  price_above_mrp: 'Above MRP',
  price_ask_accepted: 'Price ask accepted',
  price_ask_countered: 'Counter-offered',
  price_ask_needs_owner: 'Price ask for you',
  price_ask_rejected: 'Price ask refused',
  offer_expired: 'Offer expired',
  max_rounds_reached: 'Haggling limit reached',
  duplicate_message: 'Duplicate message',
  possible_duplicate_order: 'Possible repeat order',
  forwarded_message: 'Forwarded message',
  unknown_sender: 'Unknown number',
  blocked_sender: 'Blocked number',
  payment_claim_unverified: 'Payment not verified',
  injection_suspected: 'Suspicious text',
  no_approval_record: 'Number not approved',
  guard_blocked: 'Stopped by guard',
  commitment_blocked: 'Unapproved promise',
  kill_switch_on: 'Replies paused',
  stale_button: 'Old button',
  customer_confirmed: 'Shop confirmed',
  owner_approved: 'You approved',
  owner_rejected: 'You rejected',
  owner_edited: 'You edited',
  owner_credit_override: 'Credit hold lifted',
}

export function reason(code: string): string {
  return REASON_LABEL[code] ?? humanize(code)
}

export function reasonTone(code: string): Tone {
  if (/override|owner_approved|owner_edited/.test(code)) return 'patti'
  if (/credit|overdue|reject|floor|blocked|hold/.test(code)) return 'khata'
  if (/ambig|anomal|clarif|part|stock|moq|mov|no_match|price_request|ask/.test(code)) return 'haldi'
  if (/confirm|matched|approved/.test(code)) return 'patti'
  return 'quiet'
}

/** What the owner's tap led to, read back from the order the server saved. */
export type StampKind = 'approved' | 'held' | 'rejected' | 'pending'

/** Map the stored order status after a decision to the mark the owner sees. */
export function stampFor(status: string): StampKind {
  if (['approved', 'dispatched', 'delivered'].includes(status)) return 'approved'
  if (status === 'held') return 'held'
  if (['rejected', 'cancelled'].includes(status)) return 'rejected'
  return 'pending'
}
