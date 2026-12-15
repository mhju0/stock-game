import { LoadingLabel } from '../components/LoadingStatus'
import GameLoading from '../components/GameLoading'
import { useLanguage } from './labels'
import { useLayoutEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { isAuthenticated } from '../auth'
import { historicalIdentity, historicalPath, startHistoricalGame } from './api'
import { base, eligibleEras, eras, formattedDate, money, runPath } from './data'
import { Heading } from '../components/Heading'
import { LinkButton, Panel, Wait } from './parts'
import { useHistoricalRead, useWindowList } from './useHistorical'

const today = () => new Date().toISOString().slice(0, 10)

function windowLabel(window, lang) {
  const names = lang === 'ko' ? { KR: '한국', US: '미국', ALL: '한국 + 미국' }
    : { KR: 'Korea', US: 'US', ALL: 'Korea + US' }
  return `${names[window.market] || window.market} · ${window.currency}`
}

function focusVisibility(element) {
  const bounds = element.getBoundingClientRect()
  const viewport = window.visualViewport
  const top = viewport?.offsetTop ?? 0
  const left = viewport?.offsetLeft ?? 0
  const bottom = top + (viewport?.height ?? window.innerHeight)
  const right = left + (viewport?.width ?? window.innerWidth)
  return {
    visible: bounds.bottom > top && bounds.top < bottom && bounds.right > left && bounds.left < right,
    fullyVisible: bounds.top >= top && bounds.bottom <= bottom && bounds.left >= left && bounds.right <= right,
  }
}

export function Welcome({ showGuide }) {
  const { t } = useTranslation()
  const lang = useLanguage()
  const ko = lang === 'ko'
  const windowsQuery = useWindowList()
  const windows = windowsQuery.data?.windows || []
  const windowsUnavailable = windowsQuery.isPending || windowsQuery.isError
  const playable = !windowsUnavailable && windows.length > 0
  const signedIn = isAuthenticated()
  const accountPath = signedIn ? '/games' : '/login'
  const accountLabel = t(signedIn ? 'entry.accountGames' : 'auth.login')
  const opening = useRef(null)
  const visibleFocus = useRef(null)
  useLayoutEffect(() => {
    function rememberVisibleFocus() {
      const focused = document.activeElement
      visibleFocus.current = focused && opening.current?.contains(focused) && focusVisibility(focused).visible
        ? focused
        : null
    }

    const viewport = window.visualViewport
    document.addEventListener('focusin', rememberVisibleFocus)
    window.addEventListener('scroll', rememberVisibleFocus, { passive: true })
    window.addEventListener('resize', rememberVisibleFocus)
    viewport?.addEventListener('scroll', rememberVisibleFocus)
    viewport?.addEventListener('resize', rememberVisibleFocus)
    rememberVisibleFocus()
    return () => {
      document.removeEventListener('focusin', rememberVisibleFocus)
      window.removeEventListener('scroll', rememberVisibleFocus)
      window.removeEventListener('resize', rememberVisibleFocus)
      viewport?.removeEventListener('scroll', rememberVisibleFocus)
      viewport?.removeEventListener('resize', rememberVisibleFocus)
    }
  }, [])

  useLayoutEffect(() => {
    const focused = document.activeElement
    if (!focused || visibleFocus.current !== focused) return
    if (!focusVisibility(focused).fullyVisible) {
      focused.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    }
  }, [windowsQuery.data, windowsQuery.status])

  async function retryWindows(event) {
    const trigger = event.currentTarget
    const hadFocus = document.activeElement === trigger
    const result = await windowsQuery.refetch()
    if (hadFocus && result.isSuccess) {
      requestAnimationFrame(() => {
        if (!trigger.isConnected && document.activeElement === document.body) {
          opening.current?.closest('main')?.focus({ preventScroll: true })
        }
      })
    }
  }
  const playableEras = eligibleEras(windows)
  const [chosenDate, setChosenDate] = useState('')
  const first = windows.at(-1)?.start_date
  const last = windows.reduce((end, window) => window.end_date > end ? window.end_date : end, '')
  const date = chosenDate || first || today()
  const [year, month, day] = date.split('-')
  const displayDate = ko ? `${year}.${month}.${day}` : `${month}/${day}/${year}`
  return <>
    <div ref={opening} className="entry-welcome">
      <Heading title={t('entry.introductionTitle')} subtitle={t('entry.introduction')} />
      <nav className="entry-nav" aria-label={t('common.mainNavigation')}>
        <div>
          <Link to={accountPath} className={!playable && !windowsUnavailable ? 'tm-button tm-primary' : 'tm-button'}>{accountLabel}</Link>
          <Link to={`${base}/games`}>{t('entry.historicalSaves')}</Link>
        </div>
        <div>
          <button type="button" className="tm-text-button" onClick={showGuide}>{t('entry.guide')}</button>
          <a href={ko ? '/guide.html#ko' : '/guide.html'}>{ko ? '데모 이용 방법' : 'Demo guide'}</a>
        </div>
        <div>
          <Link to={`${base}/records`}>{ko ? '기록' : 'Records'}</Link>
          <Link to={`${base}/daily`}>{ko ? '오늘의 도전' : 'Daily challenge'}</Link>
          <Link to={`${base}/settings`}>{ko ? '설정' : 'Settings'}</Link>
        </div>
      </nav>
      {playable && <>
        <h2 className="entry-start-title">{t('entry.chooseStart')}</h2>
        <div className="tm-start-grid">
          <section className="tm-choice entry-card" aria-labelledby="entry-date-title">
            <h2 id="entry-date-title">{ko ? '직접 선택' : 'Any date'}</h2>
            <p>{ko ? '시작할 날짜를 고르세요.' : 'Pick the day and go straight there.'}</p>
            <p className="tm-date-display" aria-hidden="true">{displayDate}</p>
            <div className="tm-choice-actions">
              <label>{ko ? '시작일' : 'Start date'}
                <input type="date" min={first} max={last} value={date} onChange={e => setChosenDate(e.target.value)} />
              </label>
              <LinkButton to={`${base}/new?date=${date}`} primary>{ko ? '이 날짜로 시작' : 'Start on this date'}</LinkButton>
            </div>
          </section>
          <section className="tm-choice entry-card" aria-labelledby="entry-random-title">
            <h2 id="entry-random-title">{ko ? '랜덤 시작' : 'Random'}</h2>
            <p>{ko ? '게임을 시작하면 날짜를 알려드려요.' : 'The date is revealed when you start.'}</p>
            <p className="tm-date-display tm-dim" aria-hidden="true">??/??/????</p>
            <div className="tm-choice-actions">
              <LinkButton to={`${base}/new?random=1`}>{ko ? '랜덤으로 시작' : 'Try my luck'}</LinkButton>
            </div>
          </section>
        </div>
        {playableEras.length > 0 && <section className="tm-eras">
          <h2>{ko ? '시대를 골라 시작' : 'Or start in a named era'}</h2>
          <ul className="tm-list">
            {playableEras.map(era => <li key={era.id}>
              <Link to={`${base}/new?era=${era.id}`} className="tm-era-row">
                <strong>{era.date.slice(0, 4)}</strong>
                <span>{era[lang]}</span><span aria-hidden="true">›</span>
              </Link>
            </li>)}
          </ul>
        </section>}
      </>}
      {!playable && <section className="entry-card entry-availability">
        {windowsQuery.isPending && <GameLoading />}
        {windowsQuery.isError && <Wait lang={lang} error={windowsQuery.error} retry={retryWindows} />}
        {!windowsUnavailable && <>
          <h2>{t('entry.noPeriods')}</h2>
          <p>{t('entry.noPeriodsDetail')}</p>
        </>}
        {!windowsQuery.isPending && <p>{t('entry.resume')}</p>}
      </section>}
    </div>
  </>
}

export function Setup() {
  const lang = useLanguage()
  const ko = lang === 'ko'
  const [params] = useSearchParams()
  const query = useWindowList()
  const saved = useHistoricalRead(historicalPath)
  const navigate = useNavigate()
  const cache = useQueryClient()
  const [title, setTitle] = useState('')
  const [selected, setSelected] = useState('')
  const [manualDate, setManualDate] = useState('')
  const [cash, setCash] = useState('')
  const [duration, setDuration] = useState('')
  const [god, setGod] = useState(false)
  const [blind, setBlind] = useState(false)
  const requested = params.get('date')
  const random = params.get('random') === '1'
  const daily = params.get('daily') === '1'
  const era = eras.find(item => item.id === params.get('era'))
  const date = era?.date || requested
  const options = (query.data?.windows || []).filter(window =>
    (!era || era.market === window.market) && (!date || (window.start_date <= date && date < window.end_date)))
  const window = options.find(option => String(option.id) === selected) || options[0]
  const useKRW = window?.currency === 'KRW'
  const minCash = useKRW ? 1_000_000 : 1_000
  const maxCash = useKRW ? 1_000_000_000 : 1_000_000
  const startingCash = cash || (useKRW ? '10000000' : '10000')
  const fundName = title || `Fund ${(saved.data?.games.length || 0) + 1}`
  const mutation = useMutation({
    mutationFn: startHistoricalGame,
    onSuccess: async (game) => {
      await cache.invalidateQueries({ queryKey: ['time-machine'] })
      navigate(runPath(game.id))
    },
  })
  function submit(event) {
    event.preventDefault()
    if (!window || mutation.isPending) return
    mutation.mutate({
      window_id: window.id, title: fundName.trim(), starting_cash: startingCash, duration_days: Number(duration || era?.days || 365),
      ...(date || manualDate ? { start_date: date || manualDate } : {}), random, blind, god_mode: god, daily,
      ...(era ? { scenario_id: era.id } : {}),
    })
  }
  return <>
    <Heading title={ko ? '내 펀드 만들기' : 'Start your fund'}
      subtitle={era ? era[lang] : random ? (ko ? '랜덤 시작' : 'Random start') : date ? formattedDate(date, lang) : null} />
    {query.isPending ? <GameLoading /> : query.isError ? <Wait lang={lang} error={query.error} retry={query.refetch} />
      : !window ? <Panel title={ko ? '지원하지 않는 날짜입니다' : 'This date is unavailable'}>
        <LinkButton to={base}>{ko ? '다른 날짜 선택' : 'Choose another date'}</LinkButton>
      </Panel> : <form className="tm-setup" onSubmit={submit}>
        <Panel title={ko ? '펀드 설정' : 'Fund setup'}>
          <label>{ko ? '펀드 이름' : 'Fund name'}<input maxLength="80" value={fundName}
            onChange={event => setTitle(event.target.value)} required /></label>
          <label>{ko ? '시장 및 통화' : 'Market and currency'}<select value={String(window.id)} aria-describedby="fund-period"
            onChange={event => { setSelected(event.target.value); setCash(''); setManualDate('') }}>
            {options.map(option => <option key={option.id} value={option.id}>
              {windowLabel(option, lang)}{options.length > 1 && ` · ${option.start_date} – ${option.end_date}`}
            </option>)}
          </select></label>
          <p id="fund-period" className="tm-period">
            <span className="tm-period-market" aria-hidden="true">{windowLabel(window, lang)}</span>
            <time dateTime={window.start_date}>{formattedDate(window.start_date, lang)}</time>
            {' – '}
            <time dateTime={window.end_date}>{formattedDate(window.end_date, lang)}</time>
          </p>
          {!date && !random && !daily && <label>{ko ? '시작일' : 'Start date'}
            <input type="date" min={window.start_date} max={window.end_date} value={manualDate || window.start_date}
              onChange={event => setManualDate(event.target.value)} required />
          </label>}
          <label>{ko ? '시작 자금' : 'Starting cash'}
            <input type="number" min={minCash} max={maxCash} value={startingCash}
              onChange={event => setCash(event.target.value)} required />
          </label>
          <div className="tm-actions">
            {[minCash, minCash * 5, minCash * 10].map(value => <button className="tm-button" key={value}
              type="button" aria-pressed={Number(startingCash) === value}
              onClick={() => setCash(String(value))}>{money(value, window.currency, lang)}</button>)}
          </div>
          {random && <label className="tm-checkbox"><input type="checkbox" checked={blind}
            onChange={event => { setBlind(event.target.checked); if (event.target.checked) setGod(false) }} />
            {ko ? '블라인드 모드' : 'Blind Mode'}</label>}
          <details className="tm-disclosure">
            <summary>{ko ? '고급 설정' : 'Advanced options'}</summary>
            <label>{ko ? '운용 기간(일)' : 'Run length in days'}
              <input type="number" min="2" max="3650" value={duration || era?.days || 365}
                onChange={event => setDuration(event.target.value)} />
            </label>
            {!daily && !blind && <label className="tm-checkbox"><input type="checkbox" checked={god}
              onChange={event => setGod(event.target.checked)} />God Mode</label>}
          </details>
        </Panel>
        <div className="tm-go">
          {mutation.isError && <p role="alert">{ko ? '게임을 시작하지 못했습니다. 다시 시도해 주세요.'
            : 'The game could not start. Try again.'}</p>}
          <button className="tm-button tm-primary" disabled={mutation.isPending}>
            {mutation.isPending ? <LoadingLabel>{ko ? '시작 중' : 'Starting…'}</LoadingLabel> : (ko ? '게임 시작' : 'Start the game')}
          </button>
        </div>
      </form>}
  </>
}

export function Daily() {
  const lang = useLanguage()
  const ko = lang === 'ko'
  const query = useWindowList()
  return <>
    <Heading title={ko ? '오늘의 도전' : 'Daily challenge'}
      subtitle={ko ? '같은 데이터 구간을 고르면 누구나 같은 날에 시작합니다.' : 'Players who choose the same data window start on the same day.'} />
    {query.isPending || query.isError ? <Wait lang={lang} error={query.error} retry={query.refetch} />
      : <Panel title={ko ? '오늘의 펀드' : 'Today’s fund'}>
        {query.data.windows.length ? <LinkButton to={`${base}/new?daily=1`} primary>
          {ko ? '오늘의 도전 시작' : 'Start today’s challenge'}
        </LinkButton> : <p>{ko ? '플레이 가능한 기간이 아직 없습니다.' : 'No playable periods yet.'}</p>}
      </Panel>}
  </>
}

export function Games({ records = false }) {
  const lang = useLanguage()
  const ko = lang === 'ko'
  const identity = historicalIdentity()
  const query = useHistoricalRead(historicalPath)
  const games = query.data?.games || []
  const totals = query.data?.records
  return <>
    <Heading title={records ? (ko ? '기록' : 'Records') : (ko ? '게임' : 'Games')}
      subtitle={records ? (ko ? '운용 결과와 별을 확인하세요.' : 'Your results and stars.') : undefined}>
      {!records && <LinkButton to={base} primary>{ko ? '새 게임' : 'New game'}</LinkButton>}
    </Heading>
    {identity && (query.isPending || query.isError) ? <Wait lang={lang} error={query.error} retry={query.refetch} /> : <>
      {records && totals && <dl className="tm-kpis">
        <div><dt>{ko ? '받은 별' : 'Stars earned'}</dt><dd>{totals.stars.toLocaleString(lang)}</dd></div>
        <div><dt>{ko ? '채점한 게임' : 'Scored games'}</dt><dd>{totals.scored_games.toLocaleString(lang)}</dd></div>
      </dl>}
      <Panel title={ko ? '저장된 게임' : 'Saved games'}>
        {games.length ? <ul className="tm-list">{games.map(game => {
          const era = eras.find(item => item.id === game.scenario_id)
          return <li key={game.id}>
            <Link to={runPath(game.id)} className="tm-row">
              <span><strong>{game.title}</strong><small>{era ? era[lang] : game.start ? formattedDate(game.start, lang)
                : (ko ? '블라인드' : 'Blind Mode')}</small></span>
              <span>{game.result?.stars != null ? `★ ${game.result.stars}` : game.status === 'active'
                ? (ko ? '진행 중' : 'In progress') : (ko ? '종료' : 'Finished')}</span>
            </Link>
          </li>
        })}</ul> : <p>{ko ? '저장된 게임이 없습니다.' : 'No games saved yet.'}</p>}
      </Panel>
      {!records && <Link className="tm-inline-link" to="/games">{ko ? '기존 계정 게임' : 'Existing account games'}</Link>}
    </>}
  </>
}
