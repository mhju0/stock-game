import { apiPost } from '../api'
import { useState, useEffect, useContext, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useOutletContext, useParams } from 'react-router-dom'
import TradeModal from '../components/TradeModal'
import { getStockName } from '../utils/stockNames'
import { formatMoney, usdToKrw } from '../utils/formatters'
import SortSelect from '../components/SortSelect'
import MarketFilter from '../components/MarketFilter'
import { UserContext } from '../context/userContext'
import { useAccountQuery, useHoldingsQuery } from '../query/queries'
import { gamePath, isSessionEnded } from '../sessionRoutes'


function Dashboard() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { sessionId } = useParams()
  const { session } = useOutletContext() || {}
  const { currentUserId } = useContext(UserContext)
  const tradeDisabledReason = isSessionEnded(session) ? t('game.tradeUnavailableEnded') : ''
  const enableDevTools = import.meta.env.VITE_ENABLE_DEV_TOOLS === 'true'

  const [showDevTools, setShowDevTools] = useState(false)
  const [devCurrency, setDevCurrency] = useState('KRW')
  const [devAmount, setDevAmount] = useState('')
  const [devMessage, setDevMessage] = useState('')
  const [tradeTicker, setTradeTicker] = useState(null)
  const [sortBy, setSortBy] = useState('alloc_desc')
  const [displayCurrency, setDisplayCurrency] = useState('KRW')
  const [filterMarket, setFilterMarket] = useState('ALL')
  const [error, setError] = useState('')

  const accountQuery = useAccountQuery()
  const holdingsQuery = useHoldingsQuery()
  const { data: account, isLoading: accountLoading, isError: accountError } = accountQuery
  const { data: holdings, isLoading: holdingsLoading, isError: holdingsError } = holdingsQuery
  const holdingsSafe = useMemo(() => Array.isArray(holdings) ? holdings : [], [holdings])

  // Stock values split by market (KRW-converted). `total` is the single weight%
  // denominator so the holdings list sums to ~100% regardless of cash; kr/us feed
  // the asset breakdown.
  const stockValues = useMemo(() => {
    const rate = account?.exchange_rate
    let kr = 0, us = 0
    for (const h of holdingsSafe) {
      const v = h.total_value
      if (h.currency === 'USD') us = us !== null && Number.isFinite(v) ? us + v : null
      else kr = kr !== null && Number.isFinite(v) ? kr + v : null
    }
    const usKRW = usdToKrw(us, rate)
    return { kr, us, total: kr === null || usKRW === null ? null : kr + usKRW }
  }, [holdingsSafe, account?.exchange_rate])

  const fetchData = () => {
    setError('')
    accountQuery.refetch()
    holdingsQuery.refetch()
  }

  useEffect(() => { setError('') }, [currentUserId, sessionId])

  const addFunds = async () => {
    setDevMessage('')
    const data = await apiPost(
      `/admin/add-funds?user_id=${currentUserId}`,
      { currency: devCurrency, amount: parseFloat(devAmount) },
      (err) => setDevMessage(err)
    )
    if (data) {
      setDevMessage(`+${devCurrency === 'KRW' ? '₩' : '$'}${parseFloat(devAmount).toLocaleString()} added`)
      setDevAmount('')
      fetchData()
    }
  }

  const removeFunds = async () => {
    setDevMessage('')
    const data = await apiPost(
      `/admin/remove-funds?user_id=${currentUserId}`,
      { currency: devCurrency, amount: parseFloat(devAmount) },
      (err) => setDevMessage(err)
    )
    if (data) {
      setDevMessage(`-${devCurrency === 'KRW' ? '₩' : '$'}${parseFloat(devAmount).toLocaleString()} removed`)
      setDevAmount('')
      fetchData()
    }
  }

  const sorted = useMemo(() => {
    let filtered = holdingsSafe
    if (filterMarket !== 'ALL') filtered = filtered.filter(h => h.market === filterMarket)
    return [...filtered].sort((a, b) => {
      // Standardize everything to KRW to calculate true Value and Allocation sorts
      const rate = account?.exchange_rate
      const aValKRW = Number.isFinite(a.total_value) && (a.currency !== 'USD' || rate > 0) ? a.currency === 'USD' ? a.total_value * rate : a.total_value : null
      const bValKRW = Number.isFinite(b.total_value) && (b.currency !== 'USD' || rate > 0) ? b.currency === 'USD' ? b.total_value * rate : b.total_value : null

      switch (sortBy) {
        case 'name_asc':
          return getStockName(a.ticker, a.name, i18n.language).localeCompare(getStockName(b.ticker, b.name, i18n.language))
        case 'name_desc':
          return getStockName(b.ticker, b.name, i18n.language).localeCompare(getStockName(a.ticker, a.name, i18n.language))
        case 'alloc_desc':
        case 'value_desc':
        case 'alloc_asc':
        case 'value_asc':
          if (!Number.isFinite(aValKRW) || !Number.isFinite(bValKRW)) return Number(Number.isFinite(bValKRW)) - Number(Number.isFinite(aValKRW))
          return sortBy.endsWith('_desc') ? bValKRW - aValKRW : aValKRW - bValKRW
        case 'pnl_desc':
        case 'pnl_asc':
        {
          const aPnl = Number.isFinite(a.unrealized_pnl) && (a.currency !== 'USD' || rate > 0) ? a.currency === 'USD' ? a.unrealized_pnl * rate : a.unrealized_pnl : null
          const bPnl = Number.isFinite(b.unrealized_pnl) && (b.currency !== 'USD' || rate > 0) ? b.currency === 'USD' ? b.unrealized_pnl * rate : b.unrealized_pnl : null
          if (!Number.isFinite(aPnl) || !Number.isFinite(bPnl)) return Number(Number.isFinite(bPnl)) - Number(Number.isFinite(aPnl))
          return sortBy === 'pnl_desc' ? bPnl - aPnl : aPnl - bPnl
        }
        default:
          return 0
      }
    })
  }, [holdingsSafe, filterMarket, sortBy, account?.exchange_rate, i18n.language])

  if (error) return <div className="card" style={{ color: 'var(--danger)', textAlign: 'center' }}>{error}</div>
  if (accountLoading || holdingsLoading) return <p>{t('common.loading')}</p>
  if (accountError || holdingsError || !account || !Array.isArray(holdings)) return (
    <div className="card" style={{ textAlign: 'center', padding: 40 }}>
      <p style={{ color: 'var(--danger)', marginBottom: 12 }}>{t('common.loadError')}</p>
      <button className="btn btn-primary" onClick={fetchData}>{t('common.retry')}</button>
    </div>
  )

  const rate = account.exchange_rate
  const fmtDual = (krw) => !Number.isFinite(krw) || (displayCurrency === 'USD' && !(rate > 0))
    ? t('common.unavailable')
    : displayCurrency === 'KRW'
    ? formatMoney(krw, 'KRW')
    : formatMoney(krw / rate, 'USD')
  const fmtUSD = value => displayCurrency === 'USD' && Number.isFinite(value)
    ? formatMoney(value, 'USD')
    : fmtDual(usdToKrw(value, rate))
  const dayUp = account.daily_change_pct >= 0

  return (
    <div>
      <div className="page-header">
        <div className="page-header-copy">
          <div className="page-eyebrow">{t('game.overviewEyebrow')}</div>
          <h1 className="page-title">{t('dashboard.title')}</h1>
          <p className="page-subtitle">{t('dashboard.subtitle')}</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-primary" onClick={() => navigate(gamePath(sessionId))}>
            {t('dashboard.viewGame')}
          </button>
          <button type="button" className="btn" onClick={() => navigate('/games')}>
            {t('dashboard.viewGames')}
          </button>
        </div>
      </div>

      {tradeDisabledReason && <p className="page-subtitle">{t('game.endedReviewNote')}</p>}
      {account.valuation_available === false && <p role="status">{t('common.valuationUnavailable')}</p>}

      <section className="asset-hero">
        <div className="asset-hero-top">
          <div className="metric-label" style={{ marginBottom: 0 }}>{t('dashboard.totalValue')}</div>
          <div style={{ display: 'flex', gap: 2 }}>
            {['KRW', 'USD'].map(c => (
              <button key={c} aria-pressed={displayCurrency === c} className={`btn segmented-button ${displayCurrency === c ? 'segmented-button-selected' : ''}`} onClick={() => setDisplayCurrency(c)} style={{
                fontSize: 11, padding: '2px 8px', borderRadius: 6, lineHeight: '16px',
              }}>{c === 'KRW' ? '₩' : '$'}</button>
            ))}
          </div>
        </div>
        <div className="asset-total">{fmtDual(account.total_value_krw)}</div>
        <div className={`asset-chip ${Number.isFinite(account.daily_change_pct) ? dayUp ? 'up' : 'down' : ''}`}>
          <span>{Number.isFinite(account.daily_change_krw) && (displayCurrency === 'KRW' || rate > 0) ? `${dayUp ? '+' : '-'}${fmtDual(Math.abs(account.daily_change_krw))}` : t('common.unavailable')}</span>
          <span className="asset-chip-sep" aria-hidden="true" />
          <span title={account.daily_change_reference_date || undefined}>{Number.isFinite(account.daily_change_pct) ? `${dayUp ? '+' : ''}${account.daily_change_pct}%` : t('common.unavailable')} {t(account.daily_change_basis === 'previous_snapshot' ? 'dashboard.sinceSnapshot' : account.daily_change_basis === 'starting_value' ? 'dashboard.sinceStart' : 'dashboard.today')}</span>
        </div>
        <div className="asset-break">
          <div><div className="k">{t('dashboard.koreanStocks')}</div><div className="v">{fmtDual(stockValues.kr)}</div></div>
          <div><div className="k">{t('dashboard.usStocks')}</div><div className="v">{fmtUSD(stockValues.us)}</div></div>
          <div><div className="k">{t('dashboard.cashKRW')}</div><div className="v">{fmtDual(account.balance_krw)}</div></div>
          <div><div className="k">{t('dashboard.cashUSD')}</div><div className="v">{fmtUSD(account.balance_usd)}</div></div>
        </div>
      </section>

      <div className="card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
        <div>
          <div className="card-title" style={{ marginBottom: 6 }}>{t('dashboard.nextActionTitle')}</div>
          <p style={{ color: 'var(--text-secondary)', fontSize: 14, margin: 0 }}>
            {holdingsSafe.length === 0 ? t('dashboard.nextActionNoHoldings') : t('dashboard.nextActionHasHoldings')}
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {holdingsSafe.length === 0 ? (
            <button type="button" className="btn btn-primary" onClick={() => navigate(gamePath(sessionId, 'search'))}>
              {t('nav.search')}
            </button>
          ) : (
            <>
              <button type="button" className="btn btn-primary" onClick={() => navigate(gamePath(sessionId, 'portfolio'))}>
                {t('dashboard.viewPortfolio')}
              </button>
              <button type="button" className="btn" onClick={() => navigate(gamePath(sessionId, 'analytics'))}>
                {t('dashboard.viewAnalytics')}
              </button>
            </>
          )}
        </div>
      </div>

      {enableDevTools && (
        <button className="btn" onClick={() => setShowDevTools(!showDevTools)} style={{ marginBottom: 16, fontSize: 12, border: '1px solid var(--border)' }}>
          {showDevTools ? t('dashboard.devToolsHide') : t('dashboard.devTools')}
        </button>
      )}

      {enableDevTools && showDevTools && (
        <div className="card" style={{ marginBottom: 16, border: '1px dashed var(--accent)' }}>
          <div style={{ display: 'flex', gap: 8 }}>
            <select className="input" style={{ width: 100 }} value={devCurrency} onChange={e => setDevCurrency(e.target.value)}>
              <option value="KRW">KRW</option>
              <option value="USD">USD</option>
            </select>
            <input className="input" type="number" placeholder="Amount..." value={devAmount} onChange={e => setDevAmount(e.target.value)} />
            <button className="btn btn-buy" onClick={addFunds}>Add</button>
            <button className="btn btn-sell" onClick={removeFunds}>Remove</button>
          </div>
          {devMessage && <p style={{ marginTop: 8, fontSize: 13, color: 'var(--accent)' }}>{devMessage}</p>}
        </div>
      )}

      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <div className="card-title" style={{ marginBottom: 0 }}>{t('dashboard.myHoldings')}</div>
          
          <div style={{ display: 'flex', gap: 8 }}>
            <MarketFilter value={filterMarket} onChange={e => setFilterMarket(e.target.value)} />
            
            <SortSelect value={sortBy} onChange={e => setSortBy(e.target.value)} />
          </div>
        </div>

        {sorted.length === 0 ? (
          <div className="empty-state">
            <p>{holdingsSafe.length === 0 ? t('portfolio.emptyTitle') : t('dashboard.noHoldingsForFilter')}</p>
            {filterMarket === 'ALL' && (
              <button className="btn btn-primary" style={{ marginTop: 12 }} onClick={() => navigate(gamePath(sessionId, 'search'))}>
                {t('nav.search')}
              </button>
            )}
          </div>
        ) : (
          sorted.map(h => {
            const fmt = v => Number.isFinite(v) ? formatMoney(v, h.currency) : t('common.unavailable')
            const pnlPct = Number.isFinite(h.current_price) && h.avg_price > 0 ? `${((h.current_price - h.avg_price) / h.avg_price * 100).toFixed(2)}%` : t('common.unavailable')
            const name = getStockName(h.ticker, h.name, i18n.language)
            
            // Calculate Portfolio Weight (Allocation %)
            const hValKRW = h.currency === 'USD' ? usdToKrw(h.total_value, account?.exchange_rate) : h.total_value
            const allocPct = Number.isFinite(h.total_value) && stockValues.total > 0 ? `${((hValKRW / stockValues.total) * 100).toFixed(1)}%` : t('common.unavailable')

            return (
              <button
                key={h.ticker}
                type="button"
                className="holding-row"
                onClick={() => setTradeTicker(h.ticker)}
                aria-label={`${name}, ${t('holdings.shares', { count: h.quantity })}, ${fmt(h.current_price)}, ${pnlPct}. ${t(tradeDisabledReason ? 'stock.viewDetails' : 'stock.openTrade')}`}
              >
                <div style={{ flex: 1 }}>
                  <strong style={{ fontSize: 15 }}>{name}</strong>
                  <div className="holding-sub">
                    <span style={{ color: 'var(--accent)', fontWeight: 600 }}>{allocPct} {t('holdings.ofPortfolio')}</span> · {h.ticker}
                  </div>
                </div>
                
                <div style={{ flex: 1, textAlign: 'center', display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
                    <div style={{ fontSize: 13 }}>{t('holdings.shares', { count: h.quantity })}</div>
                    {h.sector && <div className="holding-sub">{h.sector}</div>}
                </div>

                <div style={{ flex: 1, textAlign: 'right' }}>
                  <div style={{ fontSize: 15, fontWeight: 600 }}>{fmt(h.current_price)}</div>
                  <div className={Number.isFinite(h.unrealized_pnl) ? h.unrealized_pnl >= 0 ? 'positive' : 'negative' : ''} style={{ fontSize: 13 }}>
                    {Number.isFinite(h.unrealized_pnl) && h.unrealized_pnl >= 0 ? '+' : ''}{pnlPct}
                  </div>
                </div>
              </button>
            )
          })
        )}
      </div>

      {tradeTicker && (
        <TradeModal
          ticker={tradeTicker}
          sessionId={sessionId}
          tradeDisabledReason={tradeDisabledReason}
          onClose={() => setTradeTicker(null)}
          onComplete={() => { setTradeTicker(null); fetchData() }}
        />
      )}
    </div>
  )
}

export default Dashboard
