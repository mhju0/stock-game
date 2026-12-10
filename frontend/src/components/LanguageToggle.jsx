import { useTranslation } from 'react-i18next'

export default function LanguageToggle() {
  const { i18n } = useTranslation()
  const next = i18n.resolvedLanguage === 'ko' ? 'en' : 'ko'

  function switchLanguage() {
    localStorage.setItem('lang', next)
    i18n.changeLanguage(next)
  }

  return <button type="button" className="lang-toggle" lang={next} onClick={switchLanguage}>
    {next === 'ko' ? '한국어' : 'English'}
  </button>
}
