import { getStockName } from './stockNames'

// Won and dollar holdings are ranked together in won. A holding whose value is
// unknown, or which needs a rate that is missing, goes last in both directions.
export function compareHoldings(sortBy, rate, language) {
  const name = (holding) => getStockName(holding.ticker, holding.name, language)
  const inKrw = (holding, field) => {
    const value = holding[field]
    if (!Number.isFinite(value)) return null
    if (holding.currency !== 'USD') return value
    return rate > 0 ? value * rate : null
  }
  const byAmount = (field) => (a, b) => {
    const [left, right] = [inKrw(a, field), inKrw(b, field)]
    if (!Number.isFinite(left) || !Number.isFinite(right)) return Number(Number.isFinite(right)) - Number(Number.isFinite(left))
    return sortBy.endsWith('_desc') ? right - left : left - right
  }

  switch (sortBy) {
    case 'name_asc': return (a, b) => name(a).localeCompare(name(b))
    case 'name_desc': return (a, b) => name(b).localeCompare(name(a))
    // Allocation is a share of one total, so it ranks exactly like value.
    case 'alloc_desc': case 'alloc_asc': case 'value_desc': case 'value_asc': return byAmount('total_value')
    case 'pnl_desc': case 'pnl_asc': return byAmount('unrealized_pnl')
    default: return () => 0
  }
}
