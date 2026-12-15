import { useTranslation } from 'react-i18next'
import './loading.css'

export function LoadingTrack() {
  return <span className="loading-track" aria-hidden="true"><span /></span>
}

export function LoadingLabel({ children }) {
  const { t } = useTranslation()
  return <span className="loading-label">{children || t('common.loading')}<LoadingTrack /></span>
}

export default function LoadingStatus({ label, centered = false }) {
  const { t } = useTranslation()
  return (
    <div className={centered ? 'loading-status loading-centered' : 'loading-status'} role="status">
      {label || t('common.loading')}
      <LoadingTrack />
    </div>
  )
}
