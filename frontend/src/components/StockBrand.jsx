import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { base } from '../timeMachine/data'

export default function StockBrand({ className = 'tm-brand' }) {
  const { t } = useTranslation()

  return <Link className={className} to={base}>
    <span className="stock-mark" aria-hidden="true" />
    <span>{t('entry.name')}</span>
  </Link>
}
