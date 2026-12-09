import { useTranslation } from 'react-i18next'
import { formattedDate } from './data'

export function useLanguage() {
  return useTranslation().i18n.resolvedLanguage?.startsWith('ko') ? 'ko' : 'en'
}

export function dateLabel(game, lang) {
  return game.date ? formattedDate(game.date, lang) : lang === 'ko'
    ? `${game.elapsed_days + 1}일차` : `Day ${game.elapsed_days + 1}`
}
