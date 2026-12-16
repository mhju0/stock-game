import { describe, expect, it } from 'vitest'
import { formatDateTime, formatMoney, usdToKrw } from './formatters'

describe('formatMoney', () => {
  it('groups USD thousands and keeps two decimals', () => {
    expect(formatMoney(3703.8888, 'USD')).toBe('$3,703.89')
    expect(formatMoney(185, 'USD')).toBe('$185.00')
  })

  it('groups KRW thousands without decimals', () => {
    expect(formatMoney(10_250_000.4, 'KRW')).toBe('₩10,250,000')
  })

  it('places a loss sign before the currency symbol', () => {
    expect(formatMoney(-110_000, 'KRW')).toBe('-₩110,000')
    expect(formatMoney(-111_000.25, 'USD')).toBe('-$111,000.25')
    expect(formatMoney(-0.001, 'USD')).toBe('$0.00')
  })

  it('preserves the existing Intl rounding at decimal boundaries', () => {
    expect(formatMoney(1.005, 'USD')).toBe('$1.01')
    expect(formatMoney(-1.005, 'USD')).toBe('-$1.01')
  })
})

describe('usdToKrw', () => {
  it('converts with a usable rate', () => {
    expect(usdToKrw(10, 1300)).toBe(13000)
    expect(usdToKrw(-2.5, 1300)).toBe(-3250)
  })

  it('needs no rate for zero', () => {
    expect(usdToKrw(0, null)).toBe(0)
    expect(usdToKrw(0, Number.NaN)).toBe(0)
  })

  it.each([
    [10, null], [10, undefined], [10, 0], [10, -1300], [10, Number.NaN], [10, Infinity],
    [Number.NaN, 1300], [Infinity, 1300], [null, 1300], ['10', 1300],
  ])('is unavailable, never zero, for amount %s at rate %s', (amount, rate) => {
    expect(usdToKrw(amount, rate)).toBeNull()
  })
})

describe('formatDateTime', () => {
  const noon = new Date(2026, 2, 5, 12, 30)

  it('shows the day with the time by default', () => {
    expect(formatDateTime(noon)).toBe(noon.toLocaleDateString('en-US', {
      month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    }))
    expect(formatDateTime(noon)).toContain('Mar 5')
    expect(formatDateTime(noon)).toContain('30')
  })

  it('shows only the day when the time is not wanted', () => {
    expect(formatDateTime(noon, 'en-US', false)).toBe('Mar 5')
  })

  it('follows the locale', () => {
    expect(formatDateTime(noon, 'ko-KR', false)).toBe('3월 5일')
  })

  it('accepts an ISO string', () => {
    expect(formatDateTime(noon.toISOString(), 'en-US', false)).toBe('Mar 5')
  })
})
