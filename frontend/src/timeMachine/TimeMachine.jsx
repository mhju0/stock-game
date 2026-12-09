import { dateLabel, useLanguage } from './labels'
import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, NavLink, Outlet, Route, Routes, useLocation, useOutletContext, useParams } from 'react-router-dom'
import EntryShell from '../components/EntryShell'
import { GuestModeSettings } from './settings.jsx'
import { historicalIdentity, historicalPath } from './api'
import { base, runPath } from './data'
import { Modal, Wait } from './parts'
import { Clock, God, Market, Play, Portfolio, Result, Stock } from './Run'
import { Daily, Games, Setup, Welcome } from './Start'
import { useHistoricalRead } from './useHistorical'

const GUIDE_KEY = 'stockGameHistoricalGuideSeen'

function Icon({ name }) {
  const paths = {
    games: 'm3 8 9-5 9 5-9 5z M3 12l9 5 9-5 M3 16l9 5 9-5',
    daily: 'M4 5h16v16H4z M4 10h16 M8 3v4 M16 3v4',
    settings: 'M5 7h14 M5 12h14 M5 17h14 M8 5v4 M15 10v4 M10 15v4',
    play: 'M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z',
    market: 'M3 20h18 M6 17v-5 M12 17V5 M18 17V9',
    portfolio: 'M20 13a8 8 0 1 1-9-9v9z M14 3a7 7 0 0 1 7 7h-7z',
    records: 'M7 11a5 5 0 1 0 10 0 5 5 0 0 0-10 0 M9 15l-2 6 5-2 5 2-2-6',
    god: 'm12 3 2.5 6 6.5 3-6.5 3-2.5 6-2.5-6L3 12l6.5-3z',
  }
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"
    strokeLinecap="round" strokeLinejoin="round" className="tm-icon" aria-hidden="true">
    <path d={paths[name]} />
  </svg>
}

function Guide({ close }) {
  const [lang, setLang] = useState('en')
  const ko = lang === 'ko'
  const instructions = ko ? [
    ['날짜 고르기', '과거 거래일 또는 랜덤 시작을 고르세요. 블라인드 모드에서는 종료할 때 날짜와 종목을 공개합니다.'],
    ['거래하고 시간 이동하기', '시장에서 종목을 매수하거나 매도하고 다음 거래일로 이동하세요.'],
    ['결과 확인하기', '같은 기간의 S&P 500과 비교합니다. 원금 지키기, 연 7% 속도, 시장 이기기에 별을 받습니다.'],
  ] : [
    ['Choose a date', 'Pick a past trading day or start at random. Blind Mode reveals the date and stock names when the game ends.'],
    ['Trade and advance', 'Buy or sell stocks in Market, then advance the clock to another trading day.'],
    ['See your result', 'Compare your fund with the S&P 500 over the same period. Earn stars for preserving cash, keeping a 7% annual pace and beating the market.'],
  ]
  return <Modal title={ko ? '게임 방법' : 'How to play'} id="tm-guide-title" close={close}>
    <div lang={lang} className="tm-guide">
      {instructions.map(([title, body]) => <section key={title}><h3>{title}</h3><p>{body}</p></section>)}
      <div className="tm-actions">
        <button className="tm-button" lang={ko ? 'en' : 'ko'} onClick={() => setLang(ko ? 'en' : 'ko')}>
          {ko ? 'Read in English' : '한국어로 보기'}
        </button>
        <button className="tm-button tm-primary" onClick={close}>{ko ? '닫기' : 'Close guide'}</button>
      </div>
    </div>
  </Modal>
}

function useGuide(offerOnFirstVisit = false) {
  const guideTrigger = useRef(null)
  const [guide, setGuide] = useState(() => offerOnFirstVisit && !localStorage.getItem(GUIDE_KEY))
  function openGuide(event) {
    guideTrigger.current = event.currentTarget
    setGuide(true)
  }
  function closeGuide() {
    localStorage.setItem(GUIDE_KEY, '1')
    setGuide(false)
    requestAnimationFrame(() => (guideTrigger.current || document.getElementById('entry-main'))?.focus({ preventScroll: true }))
  }
  return { openGuide, dialog: guide ? <Guide close={closeGuide} /> : null }
}

function Shell() {
  const location = useLocation()
  const lang = useLanguage()
  const ko = lang === 'ko'
  const main = useRef(null)
  const { openGuide, dialog } = useGuide()
  const gameId = /^\/time-machine\/games\/(\d+)/.exec(location.pathname)?.[1]
  useEffect(() => {
    if (!document.querySelector('.tm-dialog[open]')) main.current?.focus({ preventScroll: true })
    window.scrollTo(0, 0)
  }, [location.pathname])
  const workspace = gameId ? [
    [runPath(gameId), ko ? '대시보드' : 'Dashboard', 'play'],
    [runPath(gameId, 'market'), ko ? '시장' : 'Market', 'market'],
    [runPath(gameId, 'portfolio'), ko ? '포트폴리오' : 'Portfolio', 'portfolio'],
  ] : []
  const shared = [
    [`${base}/games`, ko ? '게임' : 'Games', 'games'],
    [`${base}/records`, ko ? '기록' : 'Records', 'records'],
    [`${base}/daily`, ko ? '오늘의 도전' : 'Daily', 'daily'],
    [`${base}/settings`, ko ? '설정' : 'Settings', 'settings'],
  ]
  const title = ko ? '주식 타임머신' : 'Stock Time Machine'
  const navItem = ([to, label, icon]) => <NavLink key={to} to={to} end>
    <Icon name={icon} /><span>{label}</span>
  </NavLink>
  const mobile = gameId ? [...workspace, shared[1], shared[0]] : shared
  return <div className="time-machine" lang={lang}>
    <a className="tm-skip" href="#tm-main">{ko ? '본문 바로가기' : 'Skip to content'}</a>
    <aside className="tm-side">
      <Link className="tm-brand" to={base}><span className="tm-mark" aria-hidden="true" />{title}</Link>
      <nav aria-label={ko ? '주 메뉴' : 'Main navigation'}>
        {workspace.map(navItem)}
        {gameId && navItem([runPath(gameId, 'god'), 'God Mode', 'god'])}
        {shared.map(navItem)}
      </nav>
      <button className="tm-text-button" onClick={openGuide}>
        {ko ? '게임 방법' : 'How to play'}
      </button>
    </aside>
    <header className="tm-mobile-brand"><Link className="tm-brand" to={base}>
      <span className="tm-mark" aria-hidden="true" />{title}</Link></header>
    <main ref={main} tabIndex={-1} id="tm-main" className="tm-main">
      <Outlet />
    </main>
    <nav className="tm-tabs" aria-label={ko ? '모바일 메뉴' : 'Mobile navigation'}>{mobile.map(navItem)}</nav>
    {dialog}
  </div>
}

function WelcomeRoute() {
  const { openGuide, dialog } = useGuide(true)
  return <EntryShell dialog={dialog}>
    <Welcome showGuide={openGuide} />
  </EntryShell>
}

function GameFrame() {
  const { sessionId } = useParams()
  const lang = useLanguage()
  const ko = lang === 'ko'
  const query = useHistoricalRead(`${historicalPath}/${sessionId}`)
  if (!historicalIdentity()) return <Navigate to={`${base}/games`} replace />
  if (query.isPending || query.isError) return <Wait lang={lang} error={query.error} retry={query.refetch} />
  const game = query.data
  return <>
    {game.status === 'active' && <header className="tm-clockbar">
      <div><strong>{dateLabel(game, lang)}</strong>
        <small>{game.god_mode ? 'God Mode' : game.blind ? (ko ? '블라인드' : 'Blind Mode') : game.title}</small>
      </div>
      <Clock game={game} lang={lang} />
    </header>}
    <Outlet context={{ game, lang }} />
  </>
}

function RunRoute({ page }) {
  const { game } = useOutletContext()
  if (game.status !== 'active') return <Result />
  if (page === 'market') return <Market />
  if (page === 'stock') return <Stock />
  if (page === 'order') return <Stock order />
  if (page === 'portfolio') return <Portfolio />
  if (page === 'god') return <God />
  return <Play />
}

export default function TimeMachine() {
  return <Routes>
    <Route index element={<WelcomeRoute />} />
    <Route element={<Shell />}>
      <Route path="new" element={<Setup />} />
      <Route path="games" element={<Games />} />
      <Route path="records" element={<Games records />} />
      <Route path="daily" element={<Daily />} />
      <Route path="settings" element={<GuestModeSettings />} />
      <Route path="games/:sessionId" element={<GameFrame />}>
        <Route index element={<RunRoute />} />
        <Route path="market" element={<RunRoute page="market" />} />
        <Route path="stock/:ticker" element={<RunRoute page="stock" />} />
        <Route path="order/:ticker" element={<RunRoute page="order" />} />
        <Route path="portfolio" element={<RunRoute page="portfolio" />} />
        <Route path="god" element={<RunRoute page="god" />} />
      </Route>
      <Route path="*" element={<Navigate to={base} replace />} />
    </Route>
  </Routes>
}
