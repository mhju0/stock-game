import { useContext, useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigationType } from 'react-router-dom'
import ThemeToggle from './ThemeToggle'
import { EntryNavigationContext } from './entryNavigation'
import { base } from '../timeMachine/data'
import '../timeMachine/timeMachine.css'
import './entry.css'

export default function EntryShell({ children, dialog }) {
  const { t, i18n } = useTranslation()
  const lang = i18n.resolvedLanguage === 'ko' ? 'ko' : 'en'
  const next = lang === 'ko' ? 'en' : 'ko'
  const location = useLocation()
  const navigationType = useNavigationType()
  const hasNavigated = useContext(EntryNavigationContext)
  const main = useRef(null)

  useEffect(() => {
    if (!hasNavigated || (navigationType === 'REPLACE' && location.state?.openingAlias)) return
    if (!location.hash) window.scrollTo(0, 0)
    if (!main.current.closest('.entry-shell').querySelector('dialog[open]')) {
      main.current.focus({ preventScroll: true })
    }
  }, [location, navigationType, hasNavigated])

  function switchLanguage() {
    localStorage.setItem('lang', next)
    i18n.changeLanguage(next)
  }

  return <div className="time-machine entry-shell" lang={lang}>
    <a className="tm-skip" href="#entry-main">{t('common.skipToContent')}</a>
    <header className="entry-header">
      <div className="entry-width entry-header-inner">
        <div className="entry-brand">
          <Link className="tm-brand" to={base}>
            <span className="tm-mark" aria-hidden="true" />
            <span>{t('entry.name')}</span>
          </Link>
        </div>
        <div className="entry-preferences">
          <ThemeToggle compact />
          <button type="button" className="lang-toggle" lang={next} onClick={switchLanguage}>
            {next === 'ko' ? '한국어' : 'English'}
          </button>
        </div>
      </div>
    </header>
    <main ref={main} id="entry-main" tabIndex={-1} className="entry-width entry-main">
      {children}
    </main>
    {dialog}
  </div>
}
