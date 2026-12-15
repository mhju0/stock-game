import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { timeMachinePath } from '../paths'

export default function StockBrand({ className = 'tm-brand' }) {
  const { t } = useTranslation()

  return <Link className={className} to={timeMachinePath}>
    <span className="stock-mark" aria-hidden="true" />
    <span>{t('entry.name')}</span>
  </Link>
}
