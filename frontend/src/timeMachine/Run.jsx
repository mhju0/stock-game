import { dateLabel } from './labels'
import { useRef, useState } from 'react'
import { Link, useNavigate, useOutletContext, useParams, useSearchParams } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { historicalPath, historicalRequest } from './api'
import { base, formattedDate, money, percent, runPath } from './data'
import { Heading } from '../components/Heading'
import { Chart, LinkButton, Modal, Panel, PerformanceDetails, Return, Stars, Wait } from './parts'
import { useHistoricalCommand, useHistoricalRead } from './useHistorical'
import GroupedAmount from '../components/GroupedAmount'

function displayMoney(value, currency, lang) {
  return <GroupedAmount>{money(value, currency, lang)}</GroupedAmount>
}

function stockPath(game, asset, page = 'stock') {
  const params = new URLSearchParams()
  if (asset.venue) params.set('venue', asset.venue)
  return `${runPath(game.id, page)}/${encodeURIComponent(asset.symbol)}${params.size ? `?${params}` : ''}`
}

function Failure({ lang, error }) {
  if (!error) return null
  const ko = lang === 'ko'
  const messages = {
    'Insufficient cash': '주문 가능한 자금이 부족합니다.',
    'Insufficient shares': '보유 수량이 부족합니다.',
    'The instrument is not trading on this date': '이 날짜에는 거래할 수 없습니다.',
    'Game changed. Reload before retrying': '게임이 변경되었습니다. 새로고침한 뒤 다시 시도해 주세요.',
  }
  return <p className="tm-error" role="alert">{ko ? (messages[error.message] || '처리하지 못했습니다. 다시 시도해 주세요.')
    : error.message}</p>
}

export function Clock({ game, lang }) {
  const ko = lang === 'ko'
  const mutation = useHistoricalCommand(game)
  const trigger = useRef(null)
  const [finish, setFinish] = useState(false)
  const [advanceMode, setAdvanceMode] = useState('day')
  const atEnd = game.elapsed_days >= game.duration_days
  function close() {
    setFinish(false)
    trigger.current?.focus()
  }
  function complete() {
    mutation.mutate({ kind: 'finish', confirm: true }, { onSuccess: close })
  }
  const labels = {
    day: ko ? '다음 거래일' : 'Next day', week: ko ? '다음 주' : 'Next week',
    month: ko ? '다음 달' : 'Next month', end: ko ? '마지막 날로' : 'Go to last day',
  }
  return <div className="tm-clock">
    <div className="tm-clock-actions">
      {!atEnd && <>
        <button className="tm-button tm-primary" type="button" disabled={mutation.isPending}
          onClick={() => mutation.mutate({ kind: 'advance', step: advanceMode })}>{labels[advanceMode]}</button>
        <select value={advanceMode} aria-label={ko ? '이동 간격' : 'Advance by'}
          onChange={event => setAdvanceMode(event.target.value)}>
          {Object.entries(ko ? { day: '하루', week: '한 주', month: '한 달', end: '마지막 날' }
            : { day: 'Day', week: 'Week', month: 'Month', end: 'Last day' }).map(([value, label]) =>
            <option key={value} value={value}>{label}</option>)}
        </select>
      </>}
      <button type="button" ref={trigger} className={`tm-button${atEnd ? ' tm-primary' : ''}`}
        disabled={mutation.isPending} onClick={() => setFinish(true)}>{ko ? '게임 종료' : 'End game'}</button>
    </div>
    {!finish && <Failure lang={lang} error={mutation.error} />}
    {finish && <Modal title={ko ? '게임을 끝낼까요?' : 'End this game?'} id="tm-finish-title" close={close}>
      <p>{ko ? '현재 날짜의 결과를 저장합니다.' : 'Save the result as of the current date.'}</p>
      <Failure lang={lang} error={mutation.error} />
      <div className="tm-actions">
        <button className="tm-button" onClick={close} autoFocus>{ko ? '계속하기' : 'Keep playing'}</button>
        <button className="tm-button tm-primary" disabled={mutation.isPending} onClick={complete}>
          {ko ? '결과 저장' : 'Save result'}
        </button>
      </div>
    </Modal>}
  </div>
}

function Movers({ game, lang }) {
  const ko = lang === 'ko'
  const groups = [['up', ko ? '상승' : 'Up'], ['down', ko ? '하락' : 'Down']].filter(([key]) => game.movers?.[key]?.length)
  return <Panel title={ko ? '오늘의 등락 종목' : 'Today’s movers'}>
    {groups.length ? <div className="tm-movers" data-columns={groups.length}>
      {groups.map(([key, title]) => <section key={key}>
        <h3>{title}</h3>
        <ul className="tm-list">{game.movers[key].map(asset => <li key={asset.symbol + asset.venue}>
          <Link className="tm-row" to={stockPath(game, asset)}><strong>{asset.name}</strong>
            <Return value={asset.change} lang={lang} /></Link>
        </li>)}</ul>
      </section>)}
    </div> : <p>{ko ? '비교 가능한 종목이 없습니다.' : 'No comparable moves yet.'}</p>}
  </Panel>
}

function Holdings({ game, lang }) {
  const ko = lang === 'ko'
  return game.holdings?.length ? <ul className="tm-list">
    {game.holdings.map((asset, index) => <li key={`${asset.symbol}:${asset.venue}:${index}`}>
      <div className="tm-row">
        <span>
          {asset.symbol ? <Link to={stockPath(game, asset)}>{asset.name}</Link> : (ko ? '종목 정보 없음' : 'Instrument unavailable')}
          <small>{Number(asset.quantity).toLocaleString(lang)} {ko ? '주' : 'shares'}</small>
        </span>
        <span className="tm-num">{displayMoney(asset.value, game.currency, lang)}
          <small><Return value={asset.value != null && Number(asset.cost) > 0
            ? Number(asset.value) / Number(asset.cost) - 1 : null} lang={lang} /></small>
        </span>
      </div>
    </li>)}
  </ul> : <p>{ko ? '보유 종목이 없습니다.' : 'No holdings yet.'}</p>
}

function SamePeriod({ result, lang }) {
  const ko = lang === 'ko'
  if (!result) return null
  const basis = result.benchmark_currency === 'KRW' ? (ko ? '원화' : 'KRW') : (ko ? '달러' : 'USD')
  return <h2 className="tm-same">
    {ko ? `${result.trading_days}거래일 동안 펀드 ` : `Over ${result.trading_days} trading days: your fund `}
    <Return value={result.fund_return} lang={lang} />
    {ko ? `, S&P 500(${basis}) ` : `, S&P 500 (${basis}) `}
    <span className="tm-num">{percent(result.benchmark_return, lang)}</span>
  </h2>
}

export function Play() {
  const { game, lang } = useOutletContext()
  const ko = lang === 'ko'
  const result = game.performance
  const points = [
    { date: game.start, value: game.starting_cash },
    ...(game.points || []),
  ]
  const gap = result?.benchmark_currency === game.currency && result.fund_return != null && result.benchmark_return != null
    ? (result.fund_return - result.benchmark_return) * 100 : null
  const marketLink = runPath(game.id, 'market')
  return <>
    <Heading title={game.title}>
      <Link className="tm-mobile-tools" to={runPath(game.id, 'god')}>God Mode</Link>
    </Heading>
    <div className="tm-run-grid">
      <Panel className="tm-run-lead">
        <SamePeriod result={result} lang={lang} />
        <Chart points={points} label={ko ? '펀드 가치 추이' : 'Fund value over time'} />
        <div className="tm-progress"><progress max={Math.max(game.duration_days, 1)} value={game.elapsed_days}
          aria-label={ko ? '게임 진행률' : 'Run progress'} /><span>{game.elapsed_days} / {game.duration_days}</span></div>
        <Stars result={result} lang={lang} />
        <div className="tm-actions tm-summary">
          <span>{ko ? '현금' : 'Cash'} <b>{displayMoney(game.cash, game.currency, lang)}</b></span>
          {gap != null && <span className="tm-chip">
            {ko ? 'S&P 대비' : 'vs S&P'} {gap > 0 ? '+' : ''}{gap.toFixed(1)}{ko ? '%p' : ' pts'}
          </span>}
        </div>
        <PerformanceDetails result={result} currency={game.currency} lang={lang} />
      </Panel>
      <Panel title={ko ? '진행 내역' : 'Inbox'}>
        <p>{game.trades?.length ? (ko ? `체결 주문 ${game.trades.length}건` : `${game.trades.length} filled orders`)
          : (ko ? '시장에서 종목을 고른 뒤 다음 거래일로 이동하세요.' : 'Choose a stock in Market, then move to the next trading day.')}</p>
        <LinkButton to={marketLink}>{ko ? '시장 보기' : 'Open Market'}</LinkButton>
      </Panel>
      <Panel title={ko ? '보유 종목' : 'Holdings'} action={<Link to={runPath(game.id, 'portfolio')}>{ko ? '포트폴리오' : 'Portfolio'}</Link>}>
        <Holdings game={game} lang={lang} />
      </Panel>
      <Movers game={game} lang={lang} />
    </div>
  </>
}

export function Market() {
  const { game, lang } = useOutletContext()
  const ko = lang === 'ko'
  const [search, setSearch] = useState('')
  const [submitted, setSubmitted] = useState('')
  const [page, setPage] = useState(0)
  const pageSize = 25
  const params = new URLSearchParams({ session_id: game.id, search: submitted,
    limit: pageSize, offset: page * pageSize, prices: true })
  const query = useHistoricalRead(`/history/universe?${params}`)
  return <>
    <Heading title={ko ? '시장' : 'Market'} subtitle={dateLabel(game, lang)} />
    <form className="tm-search" onSubmit={event => { event.preventDefault(); setPage(0); setSubmitted(search) }}>
      <label>{ko ? '종목 또는 티커' : 'Stock or ticker'}
        <input type="search" value={search} onChange={event => setSearch(event.target.value)} maxLength="80" />
      </label>
      <button className="tm-button tm-primary">{ko ? '검색' : 'Search'}</button>
    </form>
    {query.isPending || query.isError ? <Wait lang={lang} error={query.error} retry={query.refetch} /> :
      <Panel title={ko ? '거래 종목' : 'Listed stocks'}>
        {query.data.items.length ? <ul className="tm-list">
          {query.data.items.map(asset => <li key={asset.symbol + asset.venue}>
            <Link className="tm-row" to={stockPath(game, asset)}><span><strong>{asset.name}</strong>
              {asset.symbol !== asset.name && <small>{asset.symbol} · {asset.venue}</small>}</span>
            <span className="tm-num">{displayMoney(asset.close, asset.currency, lang)}
              <small><Return value={asset.change} lang={lang} /></small></span></Link>
          </li>)}
        </ul> : <p>{ko ? '검색 결과가 없습니다.' : 'No stocks found.'}</p>}
        {query.data.total > pageSize && <div className="tm-actions">
          <button className="tm-button" onClick={() => setPage(page - 1)} disabled={!page}>{ko ? '이전' : 'Previous'}</button>
          <button className="tm-button" onClick={() => setPage(page + 1)}
            disabled={(page + 1) * pageSize >= query.data.total}>{ko ? '다음' : 'Next'}</button>
        </div>}
      </Panel>}
  </>
}

function useStock(game, future = false) {
  const { ticker } = useParams()
  const [params] = useSearchParams()
  const venue = params.get('venue')
  const query = new URLSearchParams({ session_id: game.id, version: game.version })
  if (venue) query.set('venue', venue)
  if (future) query.set('future', 'true')
  return useHistoricalRead(`/history/${encodeURIComponent(ticker)}?${query}`)
}

export function Stock({ order = false }) {
  const { game, lang } = useOutletContext()
  const ko = lang === 'ko'
  const [params] = useSearchParams()
  const [future, setFuture] = useState(params.get('future') === '1')
  const query = useStock(game, !order && Boolean(game.god_mode && future))
  if (query.isPending || query.isError) return <>
    <Wait lang={lang} error={query.error} retry={query.refetch} />
    {future && <button type="button" className="tm-button" onClick={() => setFuture(false)}>
      {ko ? '현재 가격 보기' : 'Return to current prices'}
    </button>}
  </>
  const { asset, bars, as_of: asOf } = query.data
  const close = bars.at(-1)
  const holding = game.holdings?.find(item => item.symbol === asset.symbol && item.venue === asset.venue)
  if (order) {
    const expectedDate = game.date || game.elapsed_days
    const datedClose = asOf === expectedDate && close?.date === asOf ? close : null
    return <Order game={game} lang={lang} asset={asset} close={datedClose} holding={holding} />
  }
  return <>
    <Heading title={asset.name} subtitle={asset.symbol !== asset.name ? `${asset.symbol} · ${asset.venue}` : null} />
    <Panel title={ko ? '가격 추이' : 'Price history'}>
      <div className="tm-actions">
        <strong className="tm-num">{displayMoney(close?.close, asset.currency, lang)}</strong>
        {game.god_mode && <label className="tm-checkbox"><input type="checkbox" checked={future}
          onChange={event => setFuture(event.target.checked)} />{ko ? '미래 데이터 보기' : 'Show future history'}</label>}
      </div>
      <Chart points={bars.map(bar => ({ ...bar, value: bar.close }))} label={ko ? '종가 추이' : 'Closing prices'} />
      <dl className="tm-metrics">
        {!game.blind && <div><dt>{ko ? '상장일' : 'Listed'}</dt><dd>{formattedDate(asset.listed_on, lang)}</dd></div>}
        <div><dt>{ko ? '보유 주식' : 'Shares held'}</dt><dd>{holding?.quantity ? Number(holding.quantity).toLocaleString(lang) : 0}</dd></div>
      </dl>
      <LinkButton to={stockPath(game, asset, 'order')} primary>{ko ? '주문하기' : 'Place order'}</LinkButton>
    </Panel>
  </>
}

function Order({ game, lang, asset, close, holding }) {
  const ko = lang === 'ko'
  const navigate = useNavigate()
  const mutation = useHistoricalCommand(game, () => navigate(runPath(game.id, 'portfolio')))
  const [kind, setKind] = useState('buy')
  const [quantity, setQuantity] = useState('1')
  const [liquidate, setLiquidate] = useState(false)
  const buy = kind === 'buy'
  const closeAll = !buy && liquidate
  const orderQuantity = closeAll ? Number(holding?.quantity) : Number(quantity)
  function submit(event) {
    event.preventDefault()
    mutation.mutate({
      kind, symbol: asset.symbol, venue: asset.venue,
      ...(closeAll ? { close_all: true } : { quantity: Number(quantity) }),
    })
  }
  return <>
    <Heading title={ko ? '주문' : 'Order'} subtitle={asset.name} />
    <form className="tm-setup" onSubmit={submit}>
      <Panel title={ko ? '주문 내역' : 'Order details'}>
        <fieldset className="tm-choice-buttons">
          <legend>{ko ? '주문 유형' : 'Order side'}</legend>
          <label className="tm-buy"><input type="radio" name="side" checked={buy} onChange={() => setKind('buy')} />{ko ? '매수' : 'Buy'}</label>
          <label className="tm-sell"><input type="radio" name="side" checked={!buy} onChange={() => setKind('sell')} />{ko ? '매도' : 'Sell'}</label>
        </fieldset>
        <label>{ko ? '주식 수' : 'Number of shares'}
          <input type="number" value={closeAll ? orderQuantity : quantity} onChange={event => setQuantity(event.target.value)}
            disabled={closeAll} inputMode="numeric" min="1" max={buy ? 1000000 : Math.max(1, Math.floor(Number(holding?.quantity || 0)))} required />
        </label>
        {!buy && Number(holding?.quantity) > 0 && <label className="tm-checkbox">
          <input type="checkbox" checked={liquidate} onChange={event => setLiquidate(event.target.checked)} />
          {ko ? '전량 매도' : 'Sell all shares'}
        </label>}
        <dl className="tm-metrics">
          <div><dt>{ko ? '종가' : 'Close'}</dt><dd>{displayMoney(close?.close, asset.currency, lang)}</dd></div>
          <div><dt>{ko ? '예상 주문 금액' : 'Estimated total'}</dt>
            <dd>{displayMoney(close ? Number(close.close) * orderQuantity : null, asset.currency, lang)}</dd></div>
          <div><dt>{ko ? '펀드 현금' : 'Fund cash'}</dt><dd>{displayMoney(game.cash, game.currency, lang)}</dd></div>
        </dl>
      </Panel>
      <div className="tm-go"><Failure lang={lang} error={mutation.error} />
        <button className={`tm-button tm-primary ${buy ? 'tm-buy' : 'tm-sell'}`}
          disabled={!close || mutation.isPending || (!buy && Number(holding?.quantity || 0) < (closeAll ? 0.000000000001 : 1))}>
          {buy ? (ko ? '매수 확인' : 'Confirm buy') : (ko ? '매도 확인' : 'Confirm sell')}
        </button>
      </div>
    </form>
  </>
}

export function Portfolio() {
  const { game, lang } = useOutletContext()
  const ko = lang === 'ko'
  return <>
    <Heading title={ko ? '포트폴리오' : 'Portfolio'} subtitle={dateLabel(game, lang)} />
    <div className="tm-run-grid">
      <Panel title={ko ? '펀드 가치' : 'Fund value'}>
        <dl className="tm-metrics">
          <div><dt>{ko ? '총 가치' : 'Total value'}</dt><dd>{displayMoney(game.value, game.currency, lang)}</dd></div>
          <div><dt>{ko ? '현금' : 'Cash'}</dt><dd>{displayMoney(game.cash, game.currency, lang)}</dd></div>
        </dl>
        <PerformanceDetails result={game.performance} currency={game.currency} lang={lang} />
      </Panel>
      <Panel title={ko ? '보유 종목' : 'Holdings'}><Holdings game={game} lang={lang} /></Panel>
      <Panel title={ko ? '체결 내역' : 'Filled orders'}>
        {game.trades?.length ? <ul className="tm-list">{[...game.trades].reverse().map((trade, index) => <li key={index}>
          <div className="tm-row"><span><strong>{trade.name}</strong><small className={trade.kind === 'buy' ? 'tm-buy' : 'tm-sell'}>
            {trade.kind === 'buy' ? (ko ? '매수' : 'Buy') : (ko ? '매도' : 'Sell')}
            {' · '}{Number(trade.quantity).toLocaleString(lang)} {ko ? '주' : 'shares'}</small></span>
          <span className="tm-num">{displayMoney(trade.total, game.currency, lang)}</span></div>
        </li>)}</ul> : <p>{ko ? '체결된 주문이 없습니다.' : 'No filled orders.'}</p>}
      </Panel>
    </div>
  </>
}

export function Result() {
  const { game, lang } = useOutletContext()
  const ko = lang === 'ko'
  const result = game.result
  const trigger = useRef(null)
  const navigate = useNavigate()
  const cache = useQueryClient()
  const archived = useHistoricalCommand(game)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const remove = useMutation({
    mutationFn: () => historicalRequest(`${historicalPath}/${game.id}`, { scope: 'private', method: 'DELETE' }),
    onSuccess: async () => {
      await cache.invalidateQueries({ queryKey: ['time-machine'] })
      navigate(`${base}/games`, { replace: true })
    },
  })
  function close() {
    setConfirmDelete(false)
    trigger.current?.focus()
  }
  if (!result) return null
  return <>
    <Heading title={ko ? '게임 결과' : 'Result'} />
    <article className="tm-poster">
      <p>{formattedDate(game.start, lang)} – {formattedDate(game.date, lang)}</p>
      <h2>{game.title}</h2>
      <div className="tm-poster-return"><Return value={result.fund_return} lang={lang} /></div>
      <SamePeriod result={result} lang={lang} />
      <Stars result={result} lang={lang} />
      <PerformanceDetails result={result} currency={game.currency} lang={lang} />
    </article>
    <div className="tm-actions">
      <LinkButton to={game.start ? `${base}/new?date=${game.start}` : base} primary>{ko ? '다시 플레이' : 'Play again'}</LinkButton>
      <LinkButton to={`${base}/games`}>{ko ? '게임 목록' : 'Games'}</LinkButton>
      {game.status !== 'archived' && <button className="tm-button" disabled={archived.isPending}
        onClick={() => archived.mutate({ kind: 'archive' })}>{ko ? '보관' : 'Archive'}</button>}
      <button ref={trigger} className="tm-button" type="button"
        onClick={() => setConfirmDelete(true)}>{ko ? '삭제' : 'Delete'}</button>
    </div>
    <Failure lang={lang} error={archived.error} />
    {confirmDelete && <Modal title={ko ? '저장된 게임을 삭제할까요?' : 'Delete this saved game?'}
      id="tm-delete-title" close={close}>
      <Failure lang={lang} error={remove.error} />
      <div className="tm-actions">
        <button className="tm-button" onClick={close} autoFocus>{ko ? '취소' : 'Cancel'}</button>
        <button className="tm-button tm-primary" disabled={remove.isPending}
          onClick={() => remove.mutate()}>{ko ? '게임 삭제' : 'Delete game'}</button>
      </div>
    </Modal>}
  </>
}

export function God() {
  const { game, lang } = useOutletContext()
  const ko = lang === 'ko'
  const [cash, setCash] = useState(null)
  const [date, setDate] = useState(null)
  const [confirm, setConfirm] = useState(false)
  const trigger = useRef(null)
  const mutation = useHistoricalCommand(game, () => {
    setCash(null)
    setDate(null)
  })
  function closeConfirm() {
    setConfirm(false)
    trigger.current?.focus()
  }
  return <>
    <Heading title="God Mode" />
    <Panel title={ko ? '게임 설정' : 'Run settings'}>
      <p>{ko ? '한 번 켜면 이 게임은 별과 기록 집계에서 제외됩니다.'
        : 'Turning on God Mode permanently disqualifies this run from stars and Records totals.'}</p>
      {game.blind ? <p>{ko ? '블라인드 게임에서는 사용할 수 없습니다.' : 'Unavailable in Blind Mode.'}</p>
        : <button type="button" ref={trigger} className="tm-button" aria-pressed={game.god_mode}
          disabled={mutation.isPending} onClick={() => {
            if (game.god_mode) mutation.mutate({ kind: 'god', enabled: false })
            else setConfirm(true)
          }}>
          {game.god_mode ? (ko ? 'God Mode 끄기' : 'Disable God Mode') : (ko ? 'God Mode 켜기' : 'Enable God Mode')}
        </button>}
      <Failure lang={lang} error={mutation.error} />
      {mutation.isSuccess && <p role="status">{ko ? '변경 내용을 저장했습니다.' : 'Changes saved.'}</p>}
    </Panel>
    {game.god_mode && <div className="tm-run-grid tm-tools-grid">
      <Panel title={ko ? '현금 바꾸기' : 'Edit cash'}>
        <form className="tm-tool-form" onSubmit={event => {
          event.preventDefault()
          mutation.mutate({ kind: 'god-cash', cash: cash ?? game.cash })
        }}>
          <label>{ko ? '펀드 현금' : 'Fund cash'} ({game.currency})
            <input type="number" min="0" max="1000000000000" step="0.01" required disabled={mutation.isPending}
              value={cash ?? Number(game.cash)} onChange={event => setCash(event.target.value)} />
          </label>
          <button className="tm-button" disabled={mutation.isPending}>{ko ? '현금 적용' : 'Apply cash'}</button>
        </form>
      </Panel>
      <Panel title={ko ? '날짜 이동' : 'Jump to a date'}>
        <form className="tm-tool-form" onSubmit={event => {
          event.preventDefault()
          mutation.mutate({ kind: 'god-jump', date: date || game.date })
        }}>
          <label>{ko ? '이동 날짜' : 'Destination date'}
            <input type="date" min={game.start} max={game.end} disabled={mutation.isPending}
              value={date ?? game.date} onChange={event => setDate(event.target.value)} required />
          </label>
          <p>{ko ? '이전 날짜로 이동해도 체결 내역은 유지됩니다.' : 'Rewinding keeps your filled orders.'}</p>
          <button className="tm-button" disabled={mutation.isPending}>{ko ? '이동' : 'Jump'}</button>
        </form>
      </Panel>
      <Panel title={ko ? '미래 가격 보기' : 'Future prices'}>
        <p>{ko ? '시장에서 종목을 고르면 미래 종가를 볼 수 있습니다.'
          : 'Choose a stock in Market to see its future closing prices.'}</p>
        <LinkButton to={runPath(game.id, 'market')}>{ko ? '시장 열기' : 'Open Market'}</LinkButton>
      </Panel>
    </div>}
    {confirm && <Modal title={ko ? 'God Mode를 켤까요?' : 'Enable God Mode?'}
      id="tm-god-title" close={closeConfirm}>
      <p>{ko ? '이 게임의 별과 기록 집계가 영구히 해제됩니다.'
        : 'This game will be permanently excluded from stars and Records totals.'}</p>
      <Failure lang={lang} error={mutation.error} />
      <div className="tm-actions">
        <button type="button" className="tm-button" onClick={closeConfirm} autoFocus>{ko ? '취소' : 'Cancel'}</button>
        <button type="button" className="tm-button tm-primary" disabled={mutation.isPending}
          onClick={() => mutation.mutate({ kind: 'god', enabled: true }, { onSuccess: closeConfirm })}>
          {ko ? 'God Mode 켜기' : 'Enable God Mode'}
        </button>
      </div>
    </Modal>}
  </>
}
