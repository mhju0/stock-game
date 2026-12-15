import LoadingStatus from '../components/LoadingStatus'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams } from 'react-router-dom'
import { useTransactionsQuery } from '../query/queries'
import { getStockName } from '../utils/stockNames'
import { formatMoney, formatDateTime } from '../utils/formatters'
import { gamePath } from '../sessionRoutes'
import GroupedAmount from '../components/GroupedAmount'


function Transactions() {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const { sessionId } = useParams()

  const [filter, setFilter] = useState('ALL')
  const transactionsQuery = useTransactionsQuery()
  const transactions = Array.isArray(transactionsQuery.data) ? transactionsQuery.data : []

  const filtered = filter === 'ALL'
    ? transactions
    : transactions.filter(tx => tx.transaction_type === filter)

  const filters = [
    { key: 'ALL', label: t('transactions.filterAll') },
    { key: 'BUY', label: t('transactions.buy') },
    { key: 'SELL', label: t('transactions.sell') },
    { key: 'EXCHANGE', label: t('exchange.title') },
  ]
  const transactionsHeader = (
    <div className="page-header utility-page-header">
      <div className="page-header-copy">
        <div className="page-eyebrow">{t('transactions.eyebrow')}</div>
        <h1 className="page-title">{t('transactions.title')}</h1>
        <p className="page-subtitle">{t('transactions.subtitle')}</p>
        <div className="page-header-meta">
          <span>{t('transactions.recordedCount', { count: transactions.length })}</span>
        </div>
      </div>
    </div>
  )

  if (
    transactionsQuery.isLoading ||
    (transactionsQuery.isFetching && transactionsQuery.data === undefined)
  ) return <LoadingStatus />
  if (transactionsQuery.isError) {
    return (
      <div className="card" style={{ textAlign: 'center', padding: 40 }}>
        <p style={{ color: 'var(--danger)', marginBottom: 12 }}>
          {transactionsQuery.error?.message || t('common.loadError')}
        </p>
        <button className="btn btn-primary" onClick={() => transactionsQuery.refetch()}>{t('common.retry')}</button>
      </div>
    )
  }
  if (transactions.length === 0) {
    return (
      <div>
        {transactionsHeader}
        <div className="empty-state">
          <h2 style={{ fontSize: '1.25rem', color: 'var(--text-primary)', marginBottom: 8 }}>
            {t('transactions.emptyTitle')}
          </h2>
          <p style={{ marginBottom: 18 }}>{t('transactions.emptyBody')}</p>
          <button type="button" className="btn btn-primary" onClick={() => navigate(gamePath(sessionId, 'search'))}>
            {t('nav.search')}
          </button>
        </div>
      </div>
    )
  }

  return (
    <div>
      {transactionsHeader}

      <div className="segmented-control transaction-filters">
        {filters.map(f => (
          <button
            key={f.key}
            className={`btn segmented-button ${filter === f.key ? 'segmented-button-selected' : ''}`}
            onClick={() => setFilter(f.key)}
            style={{
              fontSize: '0.8125rem', padding: '6px 14px',
            }}
          >
            {f.label}
          </button>
        ))}
      </div>

      <div className="card">
        {filtered.length === 0 ? (
          <div className="empty-state" style={{ padding: '24px 0' }}>
            {t('transactions.emptyFilter')}
          </div>
        ) : filtered.map(tx => {
          const fmt = v => formatMoney(v, tx.currency)
          const date = formatDateTime(tx.created_at, i18n.language === 'ko' ? 'ko-KR' : 'en-US')
          const typeColor = tx.transaction_type === 'BUY' ? 'var(--buy)'
            : tx.transaction_type === 'SELL' ? 'var(--sell)' : 'var(--accent)'
          const typeBg = tx.transaction_type === 'BUY' ? 'var(--buy-bg)'
            : tx.transaction_type === 'SELL' ? 'var(--sell-bg)' : 'var(--accent-bg)'
          const typeLabel = tx.transaction_type === 'BUY' ? t('transactions.buy')
            : tx.transaction_type === 'SELL' ? t('transactions.sell') : t('exchange.title')
          const stockName = getStockName(tx.ticker, tx.name, i18n.language)

          return (
            <div key={tx.id} className="transaction-row">
              <div className="transaction-main">
                <span style={{
                  padding: '4px 10px', borderRadius: 6, fontSize: '0.75rem',
                  fontWeight: 600, background: typeBg, color: typeColor,
                  minWidth: 40, textAlign: 'center', maxWidth: '100%',
                }}>
                  {typeLabel}
                </span>
                <div style={{ minWidth: 0 }}>
                  {tx.transaction_type === 'EXCHANGE' ? (() => {
                    const fromCur = tx.currency
                    const toCur = tx.ticker.split('/')[1] || (fromCur === 'KRW' ? 'USD' : 'KRW')
                    const fromAmt = fromCur === 'KRW'
                      ? `₩${Math.round(tx.total_amount).toLocaleString()}`
                      : formatMoney(Number(tx.total_amount), 'USD')
                    const convertedAmt = fromCur === 'KRW'
                      ? tx.total_amount / tx.price
                      : tx.total_amount * tx.price
                    const toAmt = toCur === 'KRW'
                      ? `₩${Math.round(convertedAmt).toLocaleString()}`
                      : formatMoney(Number(convertedAmt), 'USD')
                    return (
                      <>
                        <strong style={{ fontSize: '0.9375rem' }}><GroupedAmount>{fromAmt}</GroupedAmount> → <GroupedAmount>{toAmt}</GroupedAmount></strong>
                        <div className="row-meta" style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                          ₩{Number(tx.price).toLocaleString()} / $1
                        </div>
                      </>
                    )
                  })() : (
                    <>
                      <strong style={{ fontSize: '0.9375rem' }}>{stockName}</strong>
                      <div className="row-meta" style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>
                        {tx.quantity} × {fmt(tx.price)}
                      </div>
                    </>
                  )}
                </div>
              </div>
              <div className="transaction-meta">
                {tx.transaction_type === 'EXCHANGE' ? (
                  <div style={{ fontSize: '0.8125rem', color: 'var(--text-secondary)' }}>{t('exchange.title')}</div>
                ) : (
                  <div style={{ fontSize: '0.9375rem', fontWeight: 600 }}><GroupedAmount>{fmt(tx.total_amount)}</GroupedAmount></div>
                )}
                <div style={{ fontSize: '0.75rem', color: 'var(--text-secondary)' }}>{date}</div>
                {tx.transaction_type === 'SELL' && tx.realized_pnl !== 0 && (
                  <div style={{ fontSize: '0.75rem', color: Number.isFinite(tx.realized_pnl) ? tx.realized_pnl > 0 ? 'var(--positive)' : 'var(--negative)' : undefined }}>
                    {Number.isFinite(tx.realized_pnl) ? `${tx.realized_pnl > 0 ? '+' : ''}${fmt(tx.realized_pnl)}` : t('common.unavailable')}
                  </div>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export default Transactions
