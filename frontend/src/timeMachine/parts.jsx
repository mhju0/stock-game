import LoadingStatus from '../components/LoadingStatus'
import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import { money, percent } from './data'
import GroupedAmount from '../components/GroupedAmount'

export function Return({ value, lang }) {
  return <span className={`tm-num ${value > 0 ? 'tm-gain' : value < 0 ? 'tm-loss' : ''}`}>{percent(value, lang)}</span>
}

export function Panel({ title, action, children, className = '' }) {
  return <section className={`tm-panel ${className}`}>
    {title && <header className="tm-panel-head"><h2>{title}</h2>{action}</header>}
    <div className="tm-panel-body">{children}</div>
  </section>
}

export function Heading({ title, subtitle, children }) {
  return <div className="tm-heading">
    <h1>{title}</h1>
    {subtitle && <p>{subtitle}</p>}
    {children}
  </div>
}

export function Wait({ error, retry, lang }) {
  if (!error) return <LoadingStatus />
  return <div className="tm-state" role="alert">
    <p>{lang === 'ko' ? '정보를 불러오지 못했습니다.' : 'This information could not be loaded.'}</p>
    {retry && <button className="tm-button" onClick={retry}>{lang === 'ko' ? '다시 시도' : 'Try again'}</button>}
  </div>
}

export function LinkButton({ to, children, primary = false, ...props }) {
  return <Link to={to} className={`tm-button${primary ? ' tm-primary' : ''}`} {...props}>{children}</Link>
}

export function Modal({ title, children, close, id }) {
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} className="tm-dialog" aria-labelledby={id} onCancel={(event) => {
    event.preventDefault()
    close()
  }}>
    <h2 id={id}>{title}</h2>
    {children}
  </dialog>
}

export function Chart({ points, label }) {
  const values = points.map(point => Number(point.value)).filter((value, index) =>
    points[index].value != null && Number.isFinite(value))
  if (values.length < 2) return null
  const low = Math.min(...values)
  const high = Math.max(...values)
  const range = high - low || 1
  const coordinates = values.map((value, index) =>
    `${12 + 576 * index / (values.length - 1)},${133 - 112 * (value - low) / range}`).join(' ')
  return <svg className="tm-chart" viewBox="0 0 600 150" role="img" aria-label={label}>
    <path d="M12 135H588 M12 77H588 M12 20H588" className="tm-chart-grid" />
    <polyline points={coordinates} className="tm-chart-line" />
  </svg>
}

export function Stars({ result, lang }) {
  const labels = lang === 'ko' ? ['원금 지키기', '연 7% 속도', '시장 이기기']
    : ['Keep your money', '7% a year', 'Beat the market']
  if (!result?.checks) return null
  return <ul className="tm-stars">
    {['preserved', 'pace', 'benchmark'].map((key, index) => {
      const passed = result.checks[key]
      return <li key={key}>
      <span aria-hidden="true">{passed === null ? '–' : passed ? '★' : '☆'}</span>
      {labels[index]}
      <span className="tm-sr">{passed === null ? (lang === 'ko' ? '측정 불가' : 'Unavailable')
        : passed ? (lang === 'ko' ? '달성' : 'Achieved') : (lang === 'ko' ? '미달성' : 'Missed')}</span>
    </li>})}
  </ul>
}

export function PerformanceDetails({ result, currency, lang }) {
  if (!result) return null
  const ko = lang === 'ko'
  const rows = [
    [ko ? '펀드 가치' : 'Fund value', <GroupedAmount>{money(result.value, currency, lang)}</GroupedAmount>],
    [ko ? 'S&P 500 (달러)' : 'S&P 500 (USD)', percent(result.benchmark_usd_return, lang)],
    [ko ? '환율 효과' : 'FX effect', percent(result.fx_effect, lang)],
  ]
  if (result.annualised_fund != null || result.annualised_benchmark != null) {
    rows.push([ko ? '펀드 연환산' : 'Annualised fund', percent(result.annualised_fund, lang)])
    rows.push([ko ? 'S&P 500 연환산' : 'Annualised S&P 500', percent(result.annualised_benchmark, lang)])
  }
  return <details className="tm-disclosure">
    <summary>{ko ? '자세히 보기' : 'Details'}</summary>
    <dl className="tm-metrics">
      {rows.map(([title, value]) => <div key={title}><dt>{title}</dt><dd>{value}</dd></div>)}
    </dl>
  </details>
}
