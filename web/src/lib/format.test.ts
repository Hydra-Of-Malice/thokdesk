import { describe, expect, it } from 'vitest'
import { compactRupees, humanize, n, pct, reason, reasonTone, rupees, stampFor, STATUS_LABEL, STATUS_TONE } from './format'

describe('rupees', () => {
  it('drops paise on whole rupees and keeps them otherwise', () => {
    expect(rupees(432200)).toBe('₹4,322')
    expect(rupees(432250)).toBe('₹4,322.50')
  })

  it('uses Indian digit grouping', () => {
    expect(rupees(1234567800)).toBe('₹1,23,45,678')
  })

  it('shows a dash for a missing amount', () => {
    expect(rupees(null)).toBe('—')
    expect(rupees(undefined)).toBe('—')
  })
})

describe('compactRupees', () => {
  it('abbreviates thousands, lakhs and crores', () => {
    expect(compactRupees(250000)).toBe('₹2.5k')
    expect(compactRupees(25000000)).toBe('₹2.5 L')
    expect(compactRupees(2500000000)).toBe('₹2.5 Cr')
  })

  it('drops the decimal from ten units up', () => {
    expect(compactRupees(1500000)).toBe('₹15k')
    expect(compactRupees(150000000)).toBe('₹15 L')
  })

  it('falls back to full rupees under a thousand', () => {
    expect(compactRupees(99900)).toBe('₹999')
  })
})

describe('n and pct', () => {
  it('formats counts and rates, with a dash for missing values', () => {
    expect(n(123456)).toBe('1,23,456')
    expect(n(null)).toBe('—')
    expect(pct(0.959, 1)).toBe('95.9%')
    expect(pct(0.5)).toBe('50%')
    expect(pct(undefined)).toBe('—')
  })
})

describe('reason codes', () => {
  it('maps known codes to owner-facing labels', () => {
    expect(reason('credit_limit_exceeded')).toBe('Over credit limit')
    expect(reason('ambiguous_match')).toBe('Which pack?')
  })

  it('humanizes unknown codes instead of showing them raw', () => {
    expect(reason('some_new_code')).toBe('Some new code')
    expect(humanize('needs_clarification')).toBe('Needs clarification')
  })

  it('colours holds red, questions yellow and approvals green', () => {
    expect(reasonTone('credit_limit_exceeded')).toBe('khata')
    expect(reasonTone('overdue_invoice')).toBe('khata')
    expect(reasonTone('ambiguous_match')).toBe('haldi')
    expect(reasonTone('out_of_stock')).toBe('haldi')
    expect(reasonTone('owner_credit_override')).toBe('patti')
    expect(reasonTone('customer_confirmed')).toBe('patti')
    expect(reasonTone('list_price')).toBe('quiet')
  })
})

describe('order status', () => {
  it('maps the stored status after a decision to the owner stamp', () => {
    expect(stampFor('approved')).toBe('approved')
    expect(stampFor('dispatched')).toBe('approved')
    expect(stampFor('delivered')).toBe('approved')
    expect(stampFor('held')).toBe('held')
    expect(stampFor('rejected')).toBe('rejected')
    expect(stampFor('cancelled')).toBe('rejected')
    expect(stampFor('awaiting_owner_approval')).toBe('pending')
  })

  it('has a label and a tone for every status', () => {
    expect(Object.keys(STATUS_TONE).sort()).toEqual(Object.keys(STATUS_LABEL).sort())
  })
})
