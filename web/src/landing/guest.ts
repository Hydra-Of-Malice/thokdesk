import { useMeta } from '../lib/queries'
import type { GuestDemo } from '../lib/types'

/** "919999900000" -> "+91 99999 00000"; other lengths keep their digits after a plus. */
export function formatPhone(digits: string): string {
  if (digits.length === 12 && digits.startsWith('91')) return `+91 ${digits.slice(2, 7)} ${digits.slice(7)}`
  return `+${digits}`
}

/** The wa.me link that opens WhatsApp with the join message typed in. */
export function waLink(guest: Pick<GuestDemo, 'number' | 'join_text'>): string {
  return `https://wa.me/${guest.number}?text=${encodeURIComponent(guest.join_text)}`
}

/** The guest demo, when the API says it is on; otherwise null. */
export function useGuestDemo(): GuestDemo | null {
  const { data } = useMeta()
  const guest = data?.guest_demo
  return guest?.enabled && guest.number ? guest : null
}
