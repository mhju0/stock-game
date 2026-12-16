import { describe, expect, it } from 'vitest'
import { compareHoldings } from './holdings'

const won = { ticker: 'A', name: 'Alpha', currency: 'KRW', total_value: 500000, unrealized_pnl: -10000 }
const dollar = { ticker: 'B', name: 'Beta', currency: 'USD', total_value: 400, unrealized_pnl: 5 }
const unpriced = { ticker: 'C', name: 'Gamma', currency: 'KRW', total_value: null, unrealized_pnl: null }
const order = (sortBy, rate = 1300) => [unpriced, won, dollar]
  .sort(compareHoldings(sortBy, rate, 'en')).map((holding) => holding.ticker).join('')

describe('compareHoldings', () => {
  it.each([
    ['name_asc', 'ABC'], ['name_desc', 'CBA'],
    ['value_desc', 'BAC'], ['value_asc', 'ABC'], ['alloc_desc', 'BAC'], ['alloc_asc', 'ABC'],
    ['pnl_desc', 'BAC'], ['pnl_asc', 'ABC'], ['unknown', 'CAB'],
  ])('%s ranks won and dollar holdings together', (sortBy, expected) => {
    expect(order(sortBy)).toBe(expected)
  })

  it('puts dollar holdings last when there is no rate', () => {
    expect(order('value_desc', null)[0]).toBe('A')
    expect(order('value_asc', null)[0]).toBe('A')
  })
})
