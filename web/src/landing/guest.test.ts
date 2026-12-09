import { describe, expect, it } from 'vitest'
import { formatPhone, waLink } from './guest'
import { hiLang } from './lang'

describe('formatPhone', () => {
  it('groups an Indian number as +91 XXXXX XXXXX', () => {
    expect(formatPhone('919999900000')).toBe('+91 99999 00000')
  })

  it('keeps other numbers as digits after a plus', () => {
    expect(formatPhone('14155238886')).toBe('+14155238886')
  })
})

describe('waLink', () => {
  it('opens WhatsApp with the join message typed in', () => {
    expect(waLink({ number: '14155238886', join_text: 'join thok desk' })).toBe(
      'https://wa.me/14155238886?text=join%20thok%20desk',
    )
  })
})

describe('hiLang', () => {
  it('marks Devanagari text as Hindi for screen readers', () => {
    expect(hiLang('दो पेटी मैगी')).toBe('hi')
    expect(hiLang('do peti maggi')).toBeUndefined()
  })
})
