import LoadingStatus, { LoadingLabel } from '../components/LoadingStatus'
import { apiFetch } from '../api'
import { useState, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router-dom";
import { getStockName } from "../utils/stockNames";
import { formatMoney } from "../utils/formatters";
import { gamePath } from "../sessionRoutes";

const RANKING_REFRESH_WAIT_MS = 60000;
const RANKING_REQUEST_TIMEOUT_MS = 90000;
const REFERENCE_DELAY_MS = 4000;

function Market() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { sessionId } = useParams();
  const [market, setMarket] = useState("US");
  const [ranking, setRanking] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let current = true
    let retryTimer
    let refreshDeadline
    let hasRanking = false
    let referenceRequest
    let referenceAttempts = 0
    const controller = new AbortController()
    const requestDeadline = performance.now() + RANKING_REQUEST_TIMEOUT_MS
    const requestTimeout = setTimeout(() => controller.abort(), RANKING_REQUEST_TIMEOUT_MS)
    setLoading(true);
    setError("");

    function showReference() {
      if (referenceRequest) return referenceRequest
      if (referenceAttempts >= 2 || controller.signal.aborted) return Promise.resolve(false)
      referenceAttempts += 1
      referenceRequest = apiFetch(`/market/popular/${market}/reference`, { signal: controller.signal }).then(reference => {
        if (!reference?.is_reference) {
          referenceRequest = undefined
          return false
        }
        if (!current || hasRanking) return false
        setRanking(reference)
        return true
      })
      return referenceRequest
    }

    const referenceTimer = setTimeout(showReference, REFERENCE_DELAY_MS)

    async function fetchRanking(retries = 0) {
      let failure
      const data = await apiFetch(`/market/popular/${market}`, { signal: controller.signal }, (message, metadata) => {
        failure = { message, status: metadata?.status }
      })
      if (!current) return
      const inProgress = failure?.message === 'Market ranking refresh is in progress'
      const maxDelay = inProgress ? 10000 : 3000
      const backoff = Math.min(1500 * 2 ** retries, maxDelay)
      const now = Date.now()
      if (inProgress) refreshDeadline ??= now + RANKING_REFRESH_WAIT_MS
      if (!controller.signal.aborted && failure?.status === 503 && failure.message !== 'Market ranking is temporarily unavailable' &&
          (inProgress ? now < refreshDeadline : retries < 2)) {
        const remaining = Math.max(0, requestDeadline - performance.now())
        const delay = Math.min(remaining, inProgress ? Math.min(backoff, refreshDeadline - now) : backoff)
        retryTimer = setTimeout(() => fetchRanking(retries + 1), delay)
        return
      }
      hasRanking = Boolean(data)
      clearTimeout(referenceTimer)
      if (data) {
        setRanking(data)
      } else {
        const displayed = await showReference() || (current && await showReference())
        if (current && !displayed) setError(failure?.message || "");
      }
      clearTimeout(requestTimeout)
      controller.abort()
      if (current) setLoading(false);
    }

    fetchRanking()
    return () => {
      current = false
      controller.abort()
      clearTimeout(requestTimeout)
      clearTimeout(retryTimer)
      clearTimeout(referenceTimer)
    }
  }, [market, attempt]);

  const stocks = ranking?.stocks ?? [];
  const StockRow = ranking?.is_reference ? 'div' : 'button';
  const locale = i18n.language === 'ko' ? 'ko-KR' : 'en-US';
  const marketTime = new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium', timeStyle: 'short',
    timeZone: market === 'US' ? 'America/New_York' : 'Asia/Seoul',
  });
  const compactCap = new Intl.NumberFormat(locale, {
    style: 'currency', currency: market === 'US' ? 'USD' : 'KRW',
    notation: 'compact', maximumFractionDigits: 1,
  });

  const openStockDetails = (ticker) => {
    const query = `?ticker=${encodeURIComponent(ticker)}`;
    navigate(sessionId ? `${gamePath(sessionId, 'search')}${query}` : `/search${query}`);
  };

  return (
    <div>
      <div className="page-header utility-page-header">
        <div className="page-header-copy">
          <h1 className="page-title">{t('market.title')}</h1>
          <p className="page-subtitle">{t('market.subtitle')}</p>
        </div>
        <div className="segmented-control market-region-toggle" role="group" aria-label={t('market.region')}>
          {["US", "KR"].map((m) => (
            <button
              key={m}
              className={`btn segmented-button ${market === m ? 'segmented-button-selected' : ''}`}
              onClick={() => {
                if (m === market) return
                setLoading(true)
                setRanking(null)
                setMarket(m)
              }}
              aria-pressed={market === m}
            >
              {m === "US" ? t("market.us") : t("market.kr")}
            </button>
          ))}
        </div>
      </div>

      {loading && !ranking ? (
        <div className="empty-state"><LoadingStatus centered /></div>
      ) : error && !ranking ? (
        <div className="card" style={{ textAlign: 'center', padding: 40 }}>
          <p style={{ color: 'var(--danger)', marginBottom: 12 }}>{t('common.loadError')}</p>
          <button className="btn btn-primary" onClick={() => setAttempt(attempt + 1)}>{t('common.retry')}</button>
        </div>
      ) : stocks.length === 0 ? (
        <div className="empty-state">
          {t('market.empty')}
        </div>
      ) : (
        <div className="card">
          <div className="market-ranking-meta">
            <p className="market-ranking-date">{t(ranking.is_reference ? 'market.referenceAsOf' : 'market.quotesAsOf', {
              date: marketTime.format(new Date(ranking.as_of)),
              zone: market === 'US' ? 'ET' : 'KST',
            })}</p>
            {ranking.is_reference && (
              <button type="button" className="btn" disabled={loading} onClick={() => setAttempt(attempt + 1)}>
                {loading ? <LoadingLabel /> : t('common.retry')}
              </button>
            )}
          </div>
          {stocks.map((s) => {
            const name = getStockName(s.ticker, s.name, i18n.language);
            const formattedCap = compactCap.format(s.market_cap);
            const change = Number.isFinite(s.change_pct)
              ? `${s.change_pct >= 0 ? '+' : ''}${s.change_pct.toFixed(2)}%`
              : '—';
            return (
              <StockRow
                key={s.ticker}
                className={ranking.is_reference ? 'market-ranked-stock' : 'interactive-row market-ranked-stock'}
                {...(!ranking.is_reference && {
                  type: 'button',
                  onClick: () => openStockDetails(s.ticker),
                })}
              >
                <span className="market-stock-rank numeric">{s.rank}</span>
                <div className="market-stock-identity">
                  <strong>{name}</strong>
                  <span>{s.ticker} · {t('market.marketCap', { value: formattedCap })}</span>
                </div>
                <div className="market-stock-price numeric">
                  <strong>{formatMoney(s.price, s.currency)}</strong>
                  <span className={Number.isFinite(s.change_pct) ? (s.change_pct >= 0 ? 'positive' : 'negative') : ''}>
                    {change}
                    {!Number.isFinite(s.change_pct) && <span className="sr-only">{t('common.unavailable')}</span>}
                  </span>
                </div>
                {!ranking.is_reference && <span className="sr-only">{t('stock.viewDetails')}</span>}
              </StockRow>
            );
          })}
        </div>
      )}
    </div>
  );
}

export default Market;
