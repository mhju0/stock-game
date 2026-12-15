import { useTranslation } from 'react-i18next'
import { LoadingTrack } from './LoadingStatus'

export default function GameLoading({ page = false }) {
  const { t } = useTranslation()
  const title = t('games.loading')
  return (
    <div className="game-loading" role="status">
      {page ? <h1 className="page-state-title">{title}</h1> : <strong>{title}</strong>}
      <LoadingTrack />
      <p>{t('games.firstLoadHint')}</p>
    </div>
  )
}
