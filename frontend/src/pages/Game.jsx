import LoadingStatus from '../components/LoadingStatus'
import GameLoading from '../components/GameLoading'
import { apiFetch } from '../api'
import { useContext, useState, useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useOutletContext, useParams } from 'react-router-dom'
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, Legend } from 'recharts'
import { getStockName } from '../utils/stockNames'
import { formatDateTime, formatMoney } from '../utils/formatters'
import { UserContext } from '../context/userContext'
import { useGameSessionLifecycle } from '../game/useGameSessionLifecycle'
import { gamePath, sessionStatusLabelKey } from '../sessionRoutes'

function ResultMetric({ label, children, tone = '' }) {
  return (
    <div className="metric-card">
      <div className="metric-label">{label}</div>
      <div className={`metric-value ${tone}`}>{children}</div>
    </div>
  )
}

function Game() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { sessionId } = useParams()
  const { session } = useOutletContext() || {}
  const { currentUserId } = useContext(UserContext)
  
  const [benchmarkData, setBenchmarkData] = useState([])
  const [benchmarkIndex, setBenchmarkIndex] = useState('SP500')
  const [benchmarkError, setBenchmarkError] = useState('')
  const [benchmarkRetry, setBenchmarkRetry] = useState(0)
  const {
    active,
    actions,
    errors,
    performance,
    performanceError,
    performanceLoading,
    result,
    screen,
    status,
    summary,
  } = useGameSessionLifecycle(currentUserId, sessionId, session?.status)
  const missingBaseline = performance != null && !(performance.starting_value > 0)
  const portfolioData = useMemo(() => {
    if (missingBaseline || !Array.isArray(performance?.snapshots)) return []
    const startVal = performance.starting_value
    return performance.snapshots.map((snapshot) => ({
      date: snapshot.date.split('T')[0],
      change_pct: ((snapshot.value - startVal) / startVal) * 100,
      value: snapshot.value,
    }))
  }, [performance, missingBaseline])

  useEffect(() => {
    let current = true
    setBenchmarkData([])
    setBenchmarkError('')
    if (!active || missingBaseline || !Array.isArray(performance?.snapshots)) return
    // Benchmark window = the game's elapsed days (not full duration), so the
    // 0% baseline of both lines is the game start date.
    const days = Math.max(2, Math.ceil(status.days_elapsed ?? status.duration_days))

    // Fewer than 2 snapshots renders the day-one placeholder instead of the
    // chart, so skip the benchmark call entirely until then.
    if (performance.snapshots.length >= 2) {
      apiFetch(`/game/benchmark/${benchmarkIndex}?days=${days}`, {}, (error) => { if (current) setBenchmarkError(error) })
        .then(bd => { if (current && Array.isArray(bd)) setBenchmarkData(bd) })
    }
    return () => { current = false }
  }, [active, performance, status, benchmarkIndex, benchmarkRetry, missingBaseline])

  const mergedChartData = useMemo(() => {
    const map = {}
    benchmarkData.forEach(b => { map[b.date] = { date: b.date, benchmark: b.change_pct } })
    portfolioData.forEach(p => {
      const date = p.date
      if (map[date]) map[date].portfolio = p.change_pct
      else map[date] = { date, portfolio: p.change_pct }
    })
    return Object.values(map).sort((a, b) => a.date.localeCompare(b.date))
  }, [benchmarkData, portfolioData])
  const latestChartPoint = mergedChartData[mergedChartData.length - 1]
  const chartPercent = value => Number.isFinite(value) ? `${value.toFixed(2)}%` : t('common.unavailable')
  const progressPercent = status?.duration_days
    ? Math.round(Math.min(100, Math.max(0, ((status.days_elapsed || 0) / status.duration_days) * 100)))
    : 0

  const formatKRW = (v) => Number.isFinite(v) ? formatMoney(v, 'KRW') : t('common.unavailable')
  const isKo = i18n.language === 'ko'
  const locale = isKo ? 'ko-KR' : 'en-US'
  const openReplaySetup = (completedResult) => {
    navigate('/games/new', {
      state: {
        setupDefaults: {
          title: completedResult.title || status?.title || '',
          starting_balance_krw: status?.starting_balance_krw ?? completedResult.starting_value_krw,
          duration_days: completedResult.duration_days || status?.duration_days,
        },
      },
    })
  }

  if (screen === 'loading') return <GameLoading />
  if (screen === 'status-error') return (
    <div className="card" style={{ textAlign: 'center', padding: 40 }}>
      <p style={{ color: 'var(--danger)', marginBottom: 12 }}>
        {errors.status?.message || t('common.loadError')}
      </p>
      <button className="btn btn-primary" onClick={actions.refresh}>{t('common.retry')}</button>
    </div>
  )

  if (screen === 'summary-error') return (
    <div className="card" style={{ textAlign: 'center', padding: 40 }}>
      <p style={{ color: 'var(--danger)', marginBottom: 12 }}>
        {errors.summary?.message || t('common.loadError')}
      </p>
      <div style={{ display: 'flex', justifyContent: 'center', gap: 8 }}>
        <button className="btn" onClick={actions.closeSummary}>{t('common.back')}</button>
        <button className="btn btn-primary" onClick={actions.retrySummary}>{t('common.retry')}</button>
      </div>
    </div>
  )

  if (screen === 'ended-result' || screen === 'ended-result-error') {
    if (screen === 'ended-result-error') {
      return (
        <div className="card" style={{ textAlign: 'center', padding: 40 }}>
          <p style={{ color: 'var(--danger)', marginBottom: 12 }}>
            {errors.result?.message || t('common.loadError')}
          </p>
          <button className="btn btn-primary" onClick={actions.refresh}>{t('common.retry')}</button>
        </div>
      )
    }

    const completedResult = result
    const returnTone = (completedResult.total_return_krw || 0) >= 0 ? 'positive' : 'negative'
    const hasReturnAmount = completedResult.total_return_krw !== null && completedResult.total_return_krw !== undefined
    const hasReturnPct = completedResult.total_return_pct !== null && completedResult.total_return_pct !== undefined
    const realizedCurrencies = completedResult.realized_pnl?.by_currency || {}
    const realizedEntries = Object.entries(realizedCurrencies)
    const holdings = completedResult.final_holdings || []
    const hasResultData = completedResult.result_data_available
    const statusLabel = t(sessionStatusLabelKey(completedResult))

    return (
      <div>
        <div className="page-header">
          <div className="page-header-copy">
            <h1 className="page-title">{completedResult.title || status.title || t('game.title')}</h1>
            <p className="page-subtitle">{t('game.completedSubtitle')}</p>
          </div>
          <div className="page-actions">
            <button type="button" className="btn" onClick={() => navigate(gamePath(sessionId, 'transactions'))}>
              {t('nav.transactions')}
            </button>
            <button type="button" className="btn btn-primary" onClick={() => openReplaySetup(completedResult)}>
              {t('game.playAgain')}
            </button>
          </div>
        </div>

        <div className="game-status-bar game-expired">
          <div>
            <div style={{ fontSize: 14, fontWeight: 600 }}>{statusLabel}</div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              {t('game.completedBody')}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
              {formatDateTime(completedResult.start_date || status.start_date, locale, false)} → {formatDateTime(completedResult.end_date || status.end_date, locale, false)}
            </div>
          </div>
          <button className="btn" style={{ fontSize: 13, border: '1px solid var(--border)' }}
            onClick={() => navigate('/games')}>{t('nav.myGames')}</button>
        </div>

        {completedResult.ending_value_as_of && (
          <p className="page-subtitle"><time dateTime={completedResult.ending_value_as_of}>{t('game.savedValueAsOf', { date: new Date(completedResult.ending_value_as_of).toLocaleString(locale) })}</time></p>
        )}
        {completedResult.ending_value_uses_live_fx && <p className="page-subtitle">{t('game.liveFxFallback')}</p>}

        {!hasResultData && (
          <div className="summary-card">
            <div className="summary-title">{t('game.resultUnavailableTitle')}</div>
            <p className="summary-body">{t('game.resultUnavailableBody')}</p>
          </div>
        )}

        <div className="metric-grid">
          <ResultMetric label={t('game.startingValue')}>
            {Number.isFinite(completedResult.starting_value_krw)
              ? formatKRW(completedResult.starting_value_krw)
              : t('common.unavailable')}
          </ResultMetric>
          <ResultMetric label={t(completedResult.ending_value_source === 'cash_only_session_balance' ? 'game.cashOnlyValue' : 'game.endingValue')}>
            {completedResult.ending_value_krw === null || completedResult.ending_value_krw === undefined
              ? t('common.unavailable')
              : formatKRW(completedResult.ending_value_krw)}
          </ResultMetric>
          <ResultMetric label={t('game.totalReturnAmount')} tone={hasReturnAmount ? returnTone : ''}>
            {!hasReturnAmount
              ? t('common.unavailable')
              : `${completedResult.total_return_krw >= 0 ? '+' : ''}${formatKRW(completedResult.total_return_krw)}`}
          </ResultMetric>
          <ResultMetric label={t('game.totalReturnPct')} tone={hasReturnPct ? returnTone : ''}>
            {!hasReturnPct
              ? t('common.unavailable')
              : `${completedResult.total_return_pct >= 0 ? '+' : ''}${completedResult.total_return_pct}%`}
          </ResultMetric>
        </div>

        <div className="metric-grid">
          <ResultMetric label={t('game.finalCashKrw')}>
            {formatMoney(completedResult.final_cash_krw, 'KRW')}
          </ResultMetric>
          <ResultMetric label={t('game.finalCashUsd')}>
            {formatMoney(completedResult.final_cash_usd, 'USD')}
          </ResultMetric>
          <ResultMetric label={t('game.totalTrades')}>
            {completedResult.trade_count ?? 0}
          </ResultMetric>
          <ResultMetric label={t('game.exchangeCount')}>
            {completedResult.exchange_count ?? 0}
          </ResultMetric>
        </div>

        <div className="card" style={{ marginBottom: 16 }}>
          <div className="card-title">{t('analytics.realizedPnl')}</div>
          {realizedEntries.length === 0 ? (
            <p style={{ color: 'var(--text-secondary)', margin: 0 }}>
              {t('game.realizedUnavailable')}
            </p>
          ) : (
            <div className="metric-grid" style={{ marginBottom: 0 }}>
              {realizedEntries.map(([currency, amount]) => (
                <ResultMetric key={currency} label={currency} tone={amount >= 0 ? 'positive' : 'negative'}>
                  {amount >= 0 ? '+' : ''}{formatMoney(amount, currency)}
                </ResultMetric>
              ))}
            </div>
          )}
        </div>

        {(completedResult.best_stock || completedResult.worst_stock) && (
          <div className="metric-grid">
            {completedResult.best_stock && (
              <ResultMetric label={t('game.bestStock')} tone={completedResult.best_stock.realized_pnl >= 0 ? 'positive' : 'negative'}>
                {getStockName(completedResult.best_stock.ticker, completedResult.best_stock.name, i18n.language)}
                <div style={{ fontSize: 13, marginTop: 4 }}>
                  {completedResult.best_stock.realized_pnl >= 0 ? '+' : ''}{formatMoney(completedResult.best_stock.realized_pnl, completedResult.best_stock.currency)}
                </div>
              </ResultMetric>
            )}
            {completedResult.worst_stock && (
              <ResultMetric label={t('game.worstStock')} tone={completedResult.worst_stock.realized_pnl >= 0 ? 'positive' : 'negative'}>
                {getStockName(completedResult.worst_stock.ticker, completedResult.worst_stock.name, i18n.language)}
                <div style={{ fontSize: 13, marginTop: 4 }}>
                  {completedResult.worst_stock.realized_pnl >= 0 ? '+' : ''}{formatMoney(completedResult.worst_stock.realized_pnl, completedResult.worst_stock.currency)}
                </div>
              </ResultMetric>
            )}
          </div>
        )}

        <div className="card">
          <div className="card-title">{t('game.finalHoldings')}</div>
          {holdings.length === 0 ? (
            <div className="empty-state" style={{ padding: '24px 0' }}>
              <h2 style={{ fontSize: 18, color: 'var(--text-primary)', marginBottom: 8 }}>
                {t('game.noFinalHoldingsTitle')}
              </h2>
              <p>{completedResult.trade_count ? t('game.noFinalHoldingsSold') : t('game.noTradesBody')}</p>
            </div>
          ) : (
            <div>
              {holdings.map((holding) => (
                <div key={`${holding.market}-${holding.ticker}`} className="interactive-row stock-value-row" style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '14px 0', borderBottom: '1px solid var(--border-light)',
                }}>
                  <div>
                    <strong style={{ fontSize: 15 }}>
                      {getStockName(holding.ticker, holding.name, i18n.language)}
                    </strong>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                      {holding.ticker} · {holding.market}{holding.sector ? ` · ${holding.sector}` : ''}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right' }}>
                    <div style={{ fontSize: 15, fontWeight: 600 }}>
                      {t('holdings.shares', { count: holding.quantity })}
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                      {t('holdings.avgPrice')} {formatMoney(holding.avg_price, holding.currency)}
                    </div>
                    <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                      {t('game.bookCost')} {formatMoney(holding.book_cost, holding.currency)}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="cta-row" style={{ marginTop: 16 }}>
          <button className="btn btn-primary" onClick={() => openReplaySetup(completedResult)}>
            {t('game.playAgain')}
          </button>
          <button className="btn" onClick={() => navigate(gamePath(sessionId, 'portfolio'))}>
            {t('nav.portfolio')}
          </button>
          <button className="btn" onClick={() => navigate(gamePath(sessionId, 'analytics'))}>
            {t('nav.analytics')}
          </button>
        </div>
      </div>
    )
  }

  // Summary view
  if (screen === 'active-summary') {
    const hasReturn = Number.isFinite(summary.total_return)
    const isPositive = summary.total_return >= 0
    return (
      <div>
        <div className="card" style={{ textAlign: 'center', padding: 32 }}>
          {hasReturn && <div style={{ fontSize: 48, marginBottom: 8 }}>{isPositive ? '📈' : '📉'}</div>}
          <h2 style={{ fontSize: 24, fontWeight: 700, marginBottom: 4 }}>
            {!active ? (t('game.gameOver')) : (t('game.progress'))}
          </h2>
          <div className={Number.isFinite(summary.total_return_pct) ? isPositive ? 'positive' : 'negative' : ''} style={{ fontSize: 36, fontWeight: 700 }}>
            {Number.isFinite(summary.total_return_pct) ? `${isPositive ? '+' : ''}${summary.total_return_pct.toFixed(2)}%` : t('common.unavailable')}
          </div>
          <div style={{ fontSize: 15, color: 'var(--text-secondary)', marginTop: 4 }}>
            {formatKRW(summary.starting_balance)} → {Number.isFinite(summary.current_value) ? formatKRW(summary.current_value) : t('common.unavailable')}
          </div>
          <div className={hasReturn ? isPositive ? 'positive' : 'negative' : ''} style={{ fontSize: 16, marginTop: 4 }}>
            {Number.isFinite(summary.total_return) ? `${isPositive ? '+' : ''}${formatKRW(summary.total_return)}` : t('common.unavailable')}
          </div>
        </div>

        <div className="metric-grid">
          <div className="metric-card">
            <div className="metric-label">{t('game.duration')}</div>
            <div className="metric-value">{Math.round(summary.days_elapsed)}{isKo ? '일' : 'd'}</div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>/ {summary.duration_days}{isKo ? '일' : 'd'}</div>
          </div>
          <div className="metric-card">
            <div className="metric-label">{t('game.totalTrades')}</div>
            <div className="metric-value">{summary.total_trades}</div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              {t('game.buysSellsSummary', { buys: summary.total_buys, sells: summary.total_sells })}
            </div>
          </div>
          <div className="metric-card">
            <div className="metric-label">{t('analytics.winRate')}</div>
            <div className="metric-value">{Number.isFinite(summary.win_rate) ? `${summary.win_rate}%` : t('common.unavailable')}</div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>{Number.isFinite(summary.winning_trades) && Number.isFinite(summary.losing_trades) ? t('game.winLossSummary', { wins: summary.winning_trades, losses: summary.losing_trades }) : t('common.unavailable')}</div>
          </div>
          <div className="metric-card">
            <div className="metric-label">{t('analytics.realizedPnl')}</div>
            <div className="metric-value">
              {summary.realized_pnl_available !== false && Object.keys(summary.realized_pnl_by_currency || {}).length > 0
                ? Object.entries(summary.realized_pnl_by_currency).map(([currency, value]) => (
                  <div key={currency} className={value >= 0 ? 'positive' : 'negative'}>{value >= 0 ? '+' : ''}{formatMoney(value, currency)}</div>
                ))
                : summary.realized_pnl_available && summary.total_sells === 0 ? t('analytics.noSales') : t('common.unavailable')}
            </div>
          </div>
        </div>

        <div className="metric-grid">
          <div className="metric-card">
            <div className="metric-label">{t('game.peakValue')}</div>
            <div className="metric-value" style={{ fontSize: 18 }}>{formatKRW(summary.peak_value)}</div>
          </div>
          <div className="metric-card">
            <div className="metric-label">{t('game.lowestValue')}</div>
            <div className="metric-value" style={{ fontSize: 18 }}>{formatKRW(summary.trough_value)}</div>
          </div>
        </div>

        {summary.best_trade && (
          <div className="metric-grid">
            <div className="metric-card" style={{ background: 'var(--positive-bg)' }}>
              <div className="metric-label">{t('game.bestTrade')}</div>
              <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--positive)' }}>
                {getStockName(summary.best_trade.ticker, summary.best_trade.name, i18n.language)}
              </div>
              <div className={summary.best_trade.pnl >= 0 ? 'positive' : 'negative'} style={{ fontSize: 13 }}>{summary.best_trade.pnl >= 0 ? '+' : ''}{formatMoney(summary.best_trade.pnl, summary.best_trade.currency)}</div>
            </div>
            {summary.worst_trade && (
              <div className="metric-card" style={{ background: 'var(--negative-bg)' }}>
                <div className="metric-label">{t('game.worstTrade')}</div>
                <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--negative)' }}>
                  {getStockName(summary.worst_trade.ticker, summary.worst_trade.name, i18n.language)}
                </div>
                <div className={summary.worst_trade.pnl >= 0 ? 'positive' : 'negative'} style={{ fontSize: 13 }}>{summary.worst_trade.pnl >= 0 ? '+' : ''}{formatMoney(summary.worst_trade.pnl, summary.worst_trade.currency)}</div>
              </div>
            )}
          </div>
        )}

        <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
          <button className="btn" style={{ flex: 1, border: '1px solid var(--border)' }}
            onClick={actions.closeSummary}>{t('common.back')}</button>
          <button className="btn btn-primary" style={{ flex: 1 }}
            onClick={() => navigate('/games')}>{t('nav.myGames')}</button>
        </div>
      </div>
    )
  }

  return (
    <div>
      <div className="page-header overview-page-header">
        <div className="page-header-copy">
          <h1 className="page-title">{t('game.title')}</h1>
          <p className="page-subtitle">{status.title || t('game.subtitle')}</p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-primary" onClick={() => navigate(gamePath(sessionId, 'search'))}>
            {t('game.tradeNow')}
          </button>
          <button type="button" className="btn" onClick={() => navigate(gamePath(sessionId, 'portfolio'))}>
            {t('game.viewPortfolio')}
          </button>
        </div>
      </div>

      <section className="overview-hero" aria-labelledby="overview-value-title">
        <div className="overview-hero-main">
          <div id="overview-value-title" className="metric-label">{t('game.currentValue')}</div>
          <div className="overview-hero-value">{Number.isFinite(status.current_value_krw) ? formatKRW(status.current_value_krw) : t('common.unavailable')}</div>
          <div className={`overview-return ${Number.isFinite(status.current_return_pct) ? status.current_return_pct >= 0 ? 'positive' : 'negative' : ''}`}>
            <span>{Number.isFinite(status.current_return_pct) ? `${status.current_return_pct >= 0 ? '+' : ''}${status.current_return_pct}%` : t('common.unavailable')}</span>
            <small>{t('game.return')}</small>
          </div>
          <div className="overview-progress-copy">
            <span>{t('game.progressLabel')}</span>
            <strong>{t('game.progressComplete', { percent: progressPercent })}</strong>
          </div>
          <div
            className="overview-progress-track"
            role="progressbar"
            aria-label={t('game.progressLabel')}
            aria-valuemin="0"
            aria-valuemax="100"
            aria-valuenow={progressPercent}
          >
            <span style={{ transform: `scaleX(${progressPercent / 100})` }} />
          </div>
        </div>
        <div className="overview-hero-side">
          <div className="overview-side-stat">
            <span>{t('game.startingBalance')}</span>
            <strong>{formatKRW(status.starting_balance_krw)}</strong>
          </div>
          <div className="overview-side-stat">
            <span>{t('game.daysLeft')}</span>
            <strong>{!active ? t('game.done') : `${Math.round(status.days_remaining)}${isKo ? '일' : 'd'}`}</strong>
            <small>{Math.round(status.days_elapsed)}{isKo ? '일' : 'd'} / {status.duration_days}{isKo ? '일' : 'd'}</small>
          </div>
        </div>
      </section>

      <div className={`game-status-bar ${!active ? 'game-expired' : 'game-active'}`}>
        <div>
          <div className="game-status-title">
          {!active ? (t('game.endedTitle')) : (t('game.gameActive'))}
          </div>
          <div className="game-status-dates">
            {!active ? t('game.endedBody') : `${new Date(status.start_date).toLocaleDateString(i18n.language === 'ko' ? 'ko-KR' : 'en-US')} → ${new Date(status.end_date).toLocaleDateString(i18n.language === 'ko' ? 'ko-KR' : 'en-US')}`}
          </div>
          {!active && (
            <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
              {t('game.tradeUnavailableEnded')}
            </div>
          )}
        </div>
        <div className="game-status-actions">
          <button className="btn"
            onClick={actions.openSummary}>{t('game.summary')}</button>
          <button className="btn"
            onClick={() => navigate('/games')}>{t('nav.myGames')}</button>
        </div>
      </div>

      {/* Benchmark Chart */}
      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
          <div className="card-title" style={{ marginBottom: 0 }}>{t('game.vsBenchmark')}</div>
          <div style={{ display: 'flex', gap: 4 }}>
            {['SP500', 'KOSPI'].map(idx => (
              <button key={idx} className={`btn segmented-button ${benchmarkIndex === idx ? 'segmented-button-selected' : ''}`} onClick={() => setBenchmarkIndex(idx)} style={{
                fontSize: 12, padding: '4px 10px',
              }} aria-pressed={benchmarkIndex === idx}>{idx === 'SP500' ? 'S&P 500' : 'KOSPI'}</button>
            ))}
          </div>
        </div>

        {benchmarkError && (
          <div role="alert" className="form-error form-error-retry">
            <p>{benchmarkError}</p>
            <button type="button" className="btn" onClick={() => setBenchmarkRetry(value => value + 1)}>{t('common.retry')}</button>
          </div>
        )}

        {performanceLoading ? (
          <div style={{ padding: '24px 0', textAlign: 'center', color: 'var(--text-secondary)' }}>
            <LoadingStatus centered />
          </div>
        ) : performanceError || missingBaseline ? (
          <div style={{ padding: '24px 0', textAlign: 'center' }}>
            <p style={{ color: 'var(--danger)', marginBottom: 12 }}>
              {errors.performance?.message || t(missingBaseline ? 'common.valuationUnavailable' : 'common.loadError')}
            </p>
            <button className="btn btn-primary" onClick={missingBaseline ? actions.refresh : actions.retryPerformance}>
              {t('common.retry')}
            </button>
          </div>
        ) : portfolioData.length < 2 ? (
          <div style={{ padding: '24px 0', textAlign: 'center' }}>
            <svg className="empty-state-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M4 18V9M10 18V5M16 18v-7M22 18V7" /><path d="M2 20h22" />
            </svg>
            <div style={{ fontSize: 16, fontWeight: 600, marginBottom: 8 }}>{t('game.chartInsufficientTitle')}</div>
            <div style={{ fontSize: 14, color: 'var(--text-secondary)', marginBottom: 16 }}>{t('game.chartInsufficientBody')}</div>
            <div style={{ background: 'var(--bg-secondary)', borderRadius: 12, padding: 16, textAlign: 'left', fontSize: 14 }}>
              <div style={{ display: 'flex', gap: 8, marginBottom: 10, alignItems: 'center' }}>
                <span className="step-number" aria-hidden="true">1</span>
                <span>{t('game.day1StepSearch')}</span>
              </div>
              <div style={{ display: 'flex', gap: 8, marginBottom: 10, alignItems: 'center' }}>
                <span className="step-number" aria-hidden="true">2</span>
                <span>{t('game.day1StepExchange')}</span>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <span className="step-number" aria-hidden="true">3</span>
                <span>{t('game.day1StepCompare')}</span>
              </div>
            </div>
          </div>
        ) : (
          <>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 16 }}>{t('game.chartCaption')}</div>
            <div
              className="chart-visual"
              role="img"
              aria-label={`${t('game.vsBenchmark')}. ${t('game.myPortfolio')}: ${chartPercent(latestChartPoint?.portfolio)}. ${benchmarkIndex === 'SP500' ? 'S&P 500' : 'KOSPI'}: ${chartPercent(latestChartPoint?.benchmark)}.`}
            >
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={mergedChartData}>
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: 'var(--text-secondary)' }} tickLine={false} axisLine={false}
                    tickFormatter={v => `${new Date(v).getMonth() + 1}/${new Date(v).getDate()}`} />
                  <YAxis tick={{ fontSize: 11, fill: 'var(--text-secondary)' }} tickLine={false} axisLine={false} tickFormatter={v => `${v}%`} />
                  <Tooltip formatter={(value, name) => [`${value?.toFixed(2)}%`, name]}
                    labelStyle={{ fontSize: 12 }} contentStyle={{ borderRadius: 12, border: '1px solid var(--border)', fontSize: 13 }} />
                  <Legend />
                  <Line type="monotone" dataKey="portfolio" stroke="var(--accent)" strokeWidth={2}
                    dot={mergedChartData.length <= 2 ? { r: 5, fill: 'var(--accent)', stroke: 'var(--surface-panel)', strokeWidth: 2 } : false}
                    name={t('game.myPortfolio')} connectNulls isAnimationActive={false} />
                  <Line type="monotone" dataKey="benchmark" stroke="var(--text-secondary)" strokeWidth={1.5}
                    dot={mergedChartData.length <= 2 ? { r: 4, fill: 'var(--text-secondary)', stroke: 'var(--surface-panel)', strokeWidth: 2 } : false}
                    strokeDasharray="4 4"
                    name={benchmarkIndex === 'SP500' ? 'S&P 500' : 'KOSPI'} connectNulls isAnimationActive={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

export default Game
