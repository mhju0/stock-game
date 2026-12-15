import LoadingStatus from '../components/LoadingStatus'
import { apiFetch } from '../api'
import { useState, useEffect, useContext, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts'
import TradeModal from '../components/TradeModal'
import { getStockName } from '../utils/stockNames'
import { UserContext } from '../context/userContext'
import { isSessionEnded } from '../sessionRoutes'
import { formatMoney } from '../utils/formatters'
import { useWatchlistToggleMutation } from '../query/queries'


function SearchStock() {
  const { t, i18n } = useTranslation()
  const { sessionId } = useParams()
  const [searchParams] = useSearchParams()
  const { session } = useOutletContext() || {}
  const { currentUserId } = useContext(UserContext)
  const tradeDisabledReason = isSessionEnded(session) ? t('game.tradeUnavailableEnded') : ''
  
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [stock, setStock] = useState(null)
  const [history, setHistory] = useState([])
  const [historyPeriod, setHistoryPeriod] = useState('1mo')
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState('')
  const [historyRetry, setHistoryRetry] = useState(0)
  const [searching, setSearching] = useState(false)
  const [hasSearched, setHasSearched] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [retryNonce, setRetryNonce] = useState(0)
  const [tradeTicker, setTradeTicker] = useState(null)
  const [message, setMessage] = useState('')
  const [messageIsError, setMessageIsError] = useState(false)
  const [stockLoadError, setStockLoadError] = useState('')
  const [loadingStock, setLoadingStock] = useState(false)
  const [showDelayedStockLoading, setShowDelayedStockLoading] = useState(false)
  const stockRequestRef = useRef(0)
  const stockLoadingTimerRef = useRef(null)
  const translateRef = useRef(t)
  const watchlistMutation = useWatchlistToggleMutation(currentUserId)
  const selectedTicker = stock?.ticker

  useEffect(() => { translateRef.current = t }, [t])

  useEffect(() => () => {
    stockRequestRef.current++
    window.clearTimeout(stockLoadingTimerRef.current)
  }, [])

  useEffect(() => {
    const normalizedQuery = query.trim()
    let cancelled = false
    setSearching(false)
    if (normalizedQuery.length < 1) {
      setResults([])
      setHasSearched(false)
      setSearchError('')
      return
    }
    const timer = setTimeout(async () => {
      setSearching(true)
      setSearchError('')
      // apiFetch returns null on failure; the onError callback lets us tell a
      // real request failure apart from a legitimately empty result set.
      const data = await apiFetch(
        `/stock/search/${encodeURIComponent(normalizedQuery)}`,
        {},
        msg => { if (!cancelled) setSearchError(msg) },
      )
      if (cancelled) return
      setResults(Array.isArray(data) ? data : [])
      setHasSearched(true)
      setSearching(false)
    }, 300)
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [query, retryNonce])

  useEffect(() => {
    if (!selectedTicker) return
    let cancelled = false
    setHistory([])
    setHistoryError('')
    setHistoryLoading(true)
    apiFetch(`/stock/${encodeURIComponent(selectedTicker)}/history?period=${encodeURIComponent(historyPeriod)}`, {}, (error) => { if (!cancelled) setHistoryError(error) })
      .then(data => {
        if (!cancelled && Array.isArray(data)) setHistory(data)
      })
      .finally(() => {
        if (!cancelled) setHistoryLoading(false)
      })
    return () => { cancelled = true }
  }, [selectedTicker, historyPeriod, historyRetry])

  const selectStock = useCallback(async (ticker) => {
    const normalizedTicker = String(ticker || '').trim()
    if (!normalizedTicker) return false
    const requestId = ++stockRequestRef.current
    window.clearTimeout(stockLoadingTimerRef.current)
    setResults([])
    setQuery('')
    setHasSearched(false)
    setHistory([])
    setStock(null)
    setStockLoadError('')
    setLoadingStock(true)
    setShowDelayedStockLoading(false)
    stockLoadingTimerRef.current = window.setTimeout(() => {
      setShowDelayedStockLoading(true)
    }, 300)
    let loadError = ''
    const data = await apiFetch(`/stock/${encodeURIComponent(normalizedTicker)}`, {}, (error) => { loadError = error })
    if (requestId !== stockRequestRef.current) return false
    window.clearTimeout(stockLoadingTimerRef.current)
    setLoadingStock(false)
    setShowDelayedStockLoading(false)
    if (data && !data.error) {
      setStock(data)
      return true
    }
    setStockLoadError(loadError || translateRef.current('stock.notFound'))
    return false
  }, [])

  useEffect(() => {
    const ticker = (searchParams.get('ticker') || '').trim()
    if (ticker) selectStock(ticker)
  }, [searchParams, selectStock])

  const addToWatchlist = async () => {
    setMessage('')
    setMessageIsError(false)
    try {
      await watchlistMutation.mutateAsync({ ticker: stock.ticker, isInWatchlist: false })
      setMessage(`${getStockName(stock.ticker, stock.name, i18n.language)} → ${t('watchlist.title')}`)
    } catch (error) {
      setMessageIsError(true)
      setMessage(error.message || t('common.error'))
    }
  }

  const displayName = stock ? getStockName(stock.ticker, stock.name, i18n.language) : ''
  const fmt = (v) => stock?.currency === 'KRW' ? `₩${Math.round(v).toLocaleString()}` : formatMoney(v, 'USD')

  const chartData = history.map(h => ({
    date: h.date,
    close: h.close,
    label: historyPeriod === '1d'
      ? new Date(h.date).toLocaleTimeString(i18n.language === 'ko' ? 'ko-KR' : 'en-US', { hour: '2-digit', minute: '2-digit' })
      : new Date(h.date).toLocaleDateString(i18n.language === 'ko' ? 'ko-KR' : 'en-US', { month: 'short', day: 'numeric' }),
  }))

  const priceChange = chartData.length >= 2
    ? chartData[chartData.length - 1].close - chartData[0].close
    : 0
  const priceChangePct = chartData.length >= 2
    ? ((priceChange / chartData[0].close) * 100).toFixed(2)
    : 0

  return (
    <div>
      <div className="page-header trade-page-header">
        <div className="page-header-copy">
          <div className="page-eyebrow">{t('stock.tradeEyebrow')}</div>
          <h1 className="page-title">{t('stock.tradeTitle')}</h1>
          <p className="page-subtitle">{t('stock.tradeSubtitle')}</p>
        </div>
      </div>

      <div className="card trade-search-card">
        <label className="trade-search-label" htmlFor="stock-search">{t('stock.searchLabel')}</label>
        <div className="trade-search-input">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
            <circle cx="11" cy="11" r="6" />
            <path d="m16 16 5 5" />
          </svg>
          <input
            id="stock-search"
            className="input"
            placeholder="Apple, 삼성전자, TSLA..."
            aria-label={t('common.search')}
            value={query}
            onChange={e => setQuery(e.target.value)}
            autoFocus
          />
        </div>
        <p className="trade-search-hint">{t('stock.searchHint')}</p>

        {searching && <div style={{ padding: '12px 0' }}><LoadingStatus /></div>}

        {results.length > 0 && (
          <div style={{ marginTop: 8 }}>
            {results.map(r => {
              const name = getStockName(r.ticker, r.name_en || r.name, i18n.language)
              return (
                <button
                  key={r.ticker}
                  type="button"
                  onClick={() => selectStock(r.ticker)}
                  className="search-result-row"
                  aria-label={`${name} ${t('stock.viewDetails')}`}
                >
                  <strong style={{ fontSize: 15 }}>{name}</strong>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{r.ticker} · {r.exchange}</div>
                </button>
              )
            })}
          </div>
        )}

        {searchError && !searching && (
          <div className="search-empty-state">
            <div style={{ marginBottom: 12 }}>{searchError}</div>
            <button type="button" className="btn btn-primary" onClick={() => setRetryNonce(n => n + 1)}>
              {t('common.retry')}
            </button>
          </div>
        )}

        {hasSearched && !searching && !searchError && query.trim().length > 0 && results.length === 0 && (
          <div className="search-empty-state">
            {t('stock.noSearchResults')}
          </div>
        )}
      </div>

      {!stock && !loadingStock && !stockLoadError && !query.trim() && (
        <section className="trade-discovery" aria-labelledby="trade-discovery-title">
          <div className="trade-discovery-copy">
            <div className="page-eyebrow">01 — 03</div>
            <h2 id="trade-discovery-title">{t('stock.discoveryTitle')}</h2>
            <p>{t('stock.discoveryBody')}</p>
          </div>
          <ol className="trade-discovery-steps">
            {[t('stock.discoveryStepSearch'), t('stock.discoveryStepReview'), t('stock.discoveryStepTrade')].map((step, index) => (
              <li key={step}>
                <span>{String(index + 1).padStart(2, '0')}</span>
                <strong>{step}</strong>
              </li>
            ))}
          </ol>
        </section>
      )}

      {message && (
        <div className="card trade-feedback" role={messageIsError ? 'alert' : 'status'}>{message}</div>
      )}

      {loadingStock && showDelayedStockLoading && (
        <div className="card" style={{ textAlign: 'center', padding: 32, color: 'var(--text-secondary)' }}>
          <LoadingStatus centered label={t('stock.loadingDetails')} />
        </div>
      )}

      {stockLoadError && !loadingStock && !stock && (
        <div className="empty-state stock-chart-state">
          {stockLoadError}
        </div>
      )}

      {stock && (
        <div className="card stock-detail-card">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 20 }}>
            <div>
              <h2 style={{ fontSize: 20, fontWeight: 700 }}>{displayName}</h2>
              <span style={{ color: 'var(--text-secondary)', fontSize: 14 }}>{stock.ticker} · {stock.market}</span>
            </div>
            <button className="btn" onClick={addToWatchlist} disabled={watchlistMutation.isPending}
              style={{ fontSize: 13, border: '1px solid var(--border)' }}>
              + {t('watchlist.title')}
            </button>
          </div>

          <div className="price-hero">
            <div className="price-hero-label">{t('stock.price')}</div>
            <div className="price-hero-value">{fmt(stock.price)}</div>
            {chartData.length >= 2 && (
              <div className={priceChange >= 0 ? 'positive' : 'negative'} style={{ fontSize: 14, marginTop: 4 }}>
                {priceChange >= 0 ? '+' : ''}{formatMoney(priceChange, stock.currency)} ({priceChangePct}%)
              </div>
            )}
          </div>

          <div style={{ marginBottom: 20 }}>
            <div style={{ display: 'flex', gap: 4, marginBottom: 12, justifyContent: 'flex-end', flexWrap: 'wrap' }}>
              {['1d', '1w', '1mo', '3mo', '1y'].map(p => (
                <button key={p} className={`btn segmented-button ${historyPeriod === p ? 'segmented-button-selected' : ''}`} onClick={() => setHistoryPeriod(p)} style={{
                  fontSize: 12, padding: '4px 10px',
                }}>{p.toUpperCase()}</button>
              ))}
            </div>
            {historyLoading ? (
              <div className="empty-state stock-chart-state"><LoadingStatus centered /></div>
            ) : historyError ? (
              <div className="empty-state stock-chart-state" role="alert">
                <p>{historyError}</p>
                <button type="button" className="btn" onClick={() => setHistoryRetry(value => value + 1)}>{t('common.retry')}</button>
              </div>
            ) : chartData.length >= 2 ? (
              <ResponsiveContainer width="100%" height={220}>
                <LineChart data={chartData}>
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: 'var(--text-secondary)', fontFamily: 'var(--font-body)' }} tickLine={false} axisLine={false}
                    interval={Math.max(0, Math.floor(chartData.length / 5) - 1)} />
                  <YAxis tick={{ fontSize: 11, fill: 'var(--text-secondary)', fontFamily: 'var(--font-body)' }} tickLine={false} axisLine={false}
                    domain={['dataMin - 1', 'dataMax + 1']}
                    tickFormatter={v => stock.currency === 'KRW' ? `₩${(v / 1000).toFixed(0)}k` : `$${v.toFixed(0)}`} />
                  <Tooltip
                    formatter={(value) => [stock.currency === 'KRW' ? `₩${Math.round(value).toLocaleString()}` : formatMoney(value, 'USD'), '']}
                    contentStyle={{ borderRadius: 12, border: '1px solid var(--border)', fontSize: 13, fontFamily: 'var(--font-body)', background: 'var(--card-bg)' }}
                  />
                  <Line type="monotone" dataKey="close" stroke={priceChange >= 0 ? 'var(--positive)' : 'var(--negative)'}
                    strokeWidth={2} dot={false} isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <div className="empty-state stock-chart-state">
                {historyPeriod === '1d' ? t('stock.intradayDataLimited') : t('stock.chartDataLimited')}
              </div>
            )}
          </div>

          <div className="metric-grid">
            {stock.sector && <div className="metric-card" style={{ background: 'var(--bg-secondary)' }}>
              <div className="metric-label">{t('stock.sector')}</div>
              <div style={{ fontSize: 15, fontWeight: 600 }}>{stock.sector}</div>
            </div>}
            {stock.industry && <div className="metric-card" style={{ background: 'var(--bg-secondary)' }}>
              <div className="metric-label">{t('stock.industry')}</div>
              <div style={{ fontSize: 15, fontWeight: 600 }}>{stock.industry}</div>
            </div>}
          </div>

          <div className="stock-ticket-action">
            <button className="btn btn-primary"
              onClick={() => setTradeTicker(stock.ticker)}>{tradeDisabledReason ? t('stock.reviewTicket') : t('stock.openTicket')}</button>
          </div>
        </div>
      )}

      {tradeTicker && (
        <TradeModal
          ticker={tradeTicker}
          sessionId={sessionId}
          tradeDisabledReason={tradeDisabledReason}
          onClose={() => setTradeTicker(null)}
          onComplete={() => { setTradeTicker(null) }}
        />
      )}
    </div>
  )
}

export default SearchStock
