import { useTranslation } from 'react-i18next'

function MarketFilter({ value, onChange, style }) {
  const { t } = useTranslation()
  return (
    <select className="input stock-select" aria-label={t('filter.marketAriaLabel')} style={{ minWidth: 80, ...style }}
      value={value} onChange={onChange}>
      <option value="ALL">{t('filter.allMarkets')}</option>
      <option value="US">{t('filter.usOnly')}</option>
      <option value="KRX">{t('filter.krxOnly')}</option>
    </select>
  )
}

export default MarketFilter
