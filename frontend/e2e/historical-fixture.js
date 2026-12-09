const root = '/historical-games'
const window = { id: 9, market: 'KR', currency: 'KRW', start_date: '1997-11-03', end_date: '1999-04-30' }
const asset = { symbol: '000001', name: 'Fixture Electronics', venue: 'KRX', currency: 'KRW',
  listed_on: '1975-06-11', close: 54250, change: -0.015 }
const baseRun = {
  id: 23, title: 'Fund 1', currency: 'KRW', market: 'KR', status: 'active', version: 1,
  start: '1997-11-03', date: '1997-11-03', end: '1998-11-03', elapsed_days: 0, duration_days: 365,
  starting_cash: 10_000_000, cash: 10_000_000, scenario_id: 'imf',
  holdings: [], trades: [], points: [], movers: { up: [], down: [asset] },
}
const performance = {
  value: 10_200_500, fund_return: 0.02005, benchmark_return: -0.011, benchmark_usd_return: -0.0222,
  benchmark_currency: 'KRW', fx_effect: 0.003, trading_days: 15,
  annualised_fund: null, annualised_benchmark: null,
  checks: { preserved: true, pace: false, benchmark: true }, stars: 2,
}

export async function installHistoricalFixture(page, { lang = 'en', theme = 'light', guide = false, guest = true, onGuest } = {}) {
  await page.addInitScript(({ lang, theme, guide, guest }) => {
    localStorage.setItem('lang', lang)
    localStorage.setItem('stockGameTheme', theme)
    if (!guide) localStorage.setItem('stockGameHistoricalGuideSeen', '1')
    if (guest) localStorage.setItem('stockGameHistoricalGuest', 'fixture-guest-is-not-a-production-credential')
  }, { lang, theme, guide, guest })
  let run = { ...baseRun, performance }
  const finished = { ...baseRun, id: 24, status: 'completed', title: 'Long-run Fund',
    start: '1997-11-03', date: '1999-02-01', cash: 9_000_000, elapsed_days: 455,
    result: { ...performance, annualised_fund: 0.08, annualised_benchmark: 0.01 } }
  const commands = []
  await page.route('http://127.0.0.1:8000/**', async route => {
    const request = route.request()
    const method = request.method()
    const path = new URL(request.url()).pathname
    const headers = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'GET, POST, DELETE, OPTIONS',
      'Access-Control-Allow-Headers': 'authorization, content-type, x-historical-guest, idempotency-key',
    }
    const reply = (json, status = 200) => route.fulfill({ headers, json, status })
    if (method === 'OPTIONS') return route.fulfill({ status: 204, headers })
    if (path === `${root}/windows`) return reply({ windows: [window] })
    if (path === `${root}/guest`) {
      onGuest?.()
      return reply({ credential: 'fixture-guest-is-not-a-production-credential' }, 201)
    }
    if (path === root && method === 'POST') {
      const body = request.postDataJSON()
      run = { ...run, title: body.title, date: body.blind ? null : run.date, blind: body.blind }
      return reply(run, 201)
    }
    if (path === root) return reply({ games: [run, finished], records: { stars: 1403, scored_games: 520 } })
    if (path === `${root}/23`) return reply(run)
    if (path === `${root}/24`) return reply(finished)
    if (path === `${root}/23/commands`) {
      const body = request.postDataJSON()
      commands.push({ body, key: request.headers()['idempotency-key'] })
      if (body.kind === 'buy') {
        run = { ...run, cash: run.cash - body.quantity * asset.close,
          holdings: [{ ...asset, quantity: body.quantity, value: 108500, cost: 108500 }],
          trades: [{ ...asset, kind: 'buy', quantity: body.quantity, total: body.quantity * asset.close }] }
      }
      if (body.kind === 'advance') run = { ...run, elapsed_days: 1, date: '1997-11-04',
        points: [{ date: '1997-11-04', value: 10_001_000 }] }
      if (body.kind === 'finish') run = { ...run, status: 'completed', result: performance }
      if (body.kind === 'god') run = { ...run, god_mode: body.enabled, god_used: true }
      if (body.kind === 'god-cash') run = { ...run, cash: Number(body.cash) }
      if (body.kind === 'god-jump') run = { ...run, date: body.date }
      run = { ...run, version: run.version + 1 }
      return reply(run)
    }
    if (path === '/history/universe') return reply({ items: [asset], total: 1 })
    if (path === '/history/000001') return reply({
      as_of: run.date, asset,
      bars: [{ date: '1997-11-02', close: 55000 }, { date: '1997-11-03', close: asset.close }],
    })
    return reply({ detail: 'Fixture route missing' }, 404)
  })
  return commands
}
