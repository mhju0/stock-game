import { expect, test } from '@playwright/test'

for (const method of ['button', 'Enter']) {
  test(`gives immediate sign-in feedback and explains a slow server wake-up via ${method}`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: method === 'Enter' ? 250 : 400 })
    await page.addInitScript(() => localStorage.setItem('lang', 'en'))
    let finishLogin
    const responseReady = new Promise((resolve) => { finishLogin = resolve })
    await page.route('**/auth/login', async (route) => {
      if (route.request().method() === 'OPTIONS') {
        await route.fulfill({
          headers: {
            'Access-Control-Allow-Origin': '*',
            'Access-Control-Allow-Methods': 'POST',
            'Access-Control-Allow-Headers': 'content-type',
          },
        })
        return
      }
      await responseReady
      await route.fulfill({
        status: 401,
        headers: { 'Access-Control-Allow-Origin': '*' },
        json: { detail: 'Invalid username or password' },
      })
    })
    await page.goto('/login')
    await page.getByLabel('Username').fill('sample-user')
    const password = page.getByLabel('Password')
    await password.fill('wrong-password')
    if (method === 'Enter') await password.press('Enter')
    else await page.getByRole('button', { name: 'Log In' }).click()
    await expect(page.getByRole('status').filter({ hasText: 'Signing in' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Signing in…' })).toBeDisabled()
    await expect(page.locator('.auth-loading .loading-track span')).toHaveCSS('animation-name', 'loading-sweep')
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await expect(page.locator('.auth-loading .loading-track span')).toHaveCSS('animation-name', 'none')
    await expect(page.getByRole('status').filter({ hasText: 'The server may be waking up' })).toBeInViewport()
    finishLogin()
    await expect(page.getByRole('alert')).toHaveText('Invalid username or password.')
    await expect(page.getByRole('alert')).toBeInViewport()
    if (method === 'Enter') {
      await expect(password).toBeFocused()
      await expect(password).toBeInViewport()
    }
    await expect(page.getByRole('button', { name: 'Log In' })).toBeEnabled()
    await expect(page.locator('.auth-loading')).toHaveCount(0)
  })
}

for (const flow of ['login', 'register', 'demo maintenance']) {
  test(`leaving ${flow} ignores a late success response`, async ({ page }) => {
    const demo = flow === 'demo maintenance'
    const action = demo ? 'login' : flow
    await page.addInitScript(() => {
      localStorage.setItem('lang', 'en')
      localStorage.setItem('stockGameHistoricalGuideSeen', '1')
    })
    await page.route('**/historical-games/windows', route => route.fulfill({
      headers: { 'Access-Control-Allow-Origin': '*' },
      json: { windows: [] },
    }))
    let release
    const ready = new Promise(resolve => { release = resolve })
    await page.route(`**/auth/${action}`, async route => {
      const headers = {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'POST',
        'Access-Control-Allow-Headers': 'content-type',
      }
      if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers })
      await ready
      return route.fulfill({ headers, json: { access_token: 'fixture-only' } })
    })
    await page.goto(demo ? '/login/?mode=demo-maintenance' : `/${action}`)
    await page.getByLabel('Username', { exact: true }).fill('fixture-user')
    await page.getByLabel('Password', { exact: true }).fill('FixturePass123')
    if (action === 'register') await page.getByLabel('Confirm Password', { exact: true }).fill('FixturePass123')
    const request = page.waitForRequest(req => req.method() === 'POST' && req.url().endsWith(`/auth/${action}`))
    try {
      await page.locator('.auth-submit').click()
      await request
      await page.getByRole('link', { name: demo ? 'Go to standard sign-in' : 'Stock Time Machine' }).click()
      await expect(page.getByRole('heading', { name: demo ? 'Welcome back' : 'No playable periods yet' })).toBeVisible()
      if (demo) await expect(page.locator('.auth-submit')).toBeEnabled()
      const response = page.waitForResponse(res => res.request().method() === 'POST' && res.url().endsWith(`/auth/${action}`))
      release()
      await (await response).finished()
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      expect(await page.evaluate(() => localStorage.getItem('stockGameToken'))).toBeNull()
      await expect(page).toHaveURL(demo ? '/login' : '/time-machine')
    } finally {
      release()
    }
  })
}

for (const [width, height] of [[390, 844], [1440, 900]]) {
  test(`opens the first-visit guide in the middle of a ${width}px screen`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await page.route('**/historical-games/windows', route => route.fulfill({
      headers: { 'Access-Control-Allow-Origin': '*' },
      json: { windows: [] },
    }))
    await page.goto('/time-machine')
    const guide = page.getByRole('dialog', { name: 'How to play' })
    await expect(guide).toBeVisible()
    const box = await guide.boundingBox()
    expect(Math.abs(box.x + box.width / 2 - width / 2)).toBeLessThanOrEqual(1)
    expect(Math.abs(box.y + box.height / 2 - height / 2)).toBeLessThanOrEqual(1)
  })
}

test('keeps keyboard focus visible when sign-in feedback arrives elsewhere', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 400 })
  await page.addInitScript(() => localStorage.setItem('lang', 'en'))
  let release
  const ready = new Promise(resolve => { release = resolve })
  await page.route('**/auth/login', async route => {
    const headers = {
      'Access-Control-Allow-Origin': '*',
      'Access-Control-Allow-Methods': 'POST',
      'Access-Control-Allow-Headers': 'content-type',
    }
    if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers })
    await ready
    return route.fulfill({ status: 401, headers, json: { detail: 'Invalid username or password' } })
  })
  try {
    await page.goto('/login')
    await page.getByLabel('Username', { exact: true }).fill('fixture-user')
    await page.getByLabel('Password', { exact: true }).fill('wrong-password')
    await page.locator('.auth-submit').click()
    const language = page.getByRole('button', { name: '한국어', exact: true })
    await language.focus()
    await expect(page.getByRole('status').filter({ hasText: 'The server may be waking up' })).toBeVisible()
    await expect(language).toBeFocused()
    await expect(language).toBeInViewport()
    release()
    await expect(page.getByRole('alert')).toBeVisible()
    await expect(language).toBeFocused()
    await expect(language).toBeInViewport()
  } finally {
    release()
  }
})

test('registers and manages a saved legacy game through the public authentication flow', async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-08-31T00:00:00Z'))
  await page.addInitScript(() => localStorage.setItem('lang', 'en'))
  await page.setViewportSize({ width: 1440, height: 900 })
  let session = {
    id: 303, title: 'Focused game', status: 'active', is_active: true, is_expired: false,
    starting_balance_krw: 3_000_000, starting_balance_usd: 0,
    cash_krw: 3_000_000, cash_usd: 0, current_value_krw: 3_000_000, current_return_pct: 0,
    duration_days: 21, start_date: '2026-08-31T00:00:00Z', end_date: '2026-09-21T00:00:00Z',
    last_updated_at: '2026-08-31T00:00:00Z', valuation_available: true, valuation_source: 'live_market_prices',
  }
  const mutations = []
  const listQueries = []
  const authRequests = []
  const username = 'acceptance_user'
  const password = 'AcceptancePass123!'
  const encode = (value) => btoa(JSON.stringify(value)).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '')
  const token = `${encode({ alg: 'none' })}.${encode({ sub: '7', exp: Date.parse('2026-08-31T01:00:00Z') / 1000 })}.test`
  await page.route('http://127.0.0.1:8000/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const respond = (body, status = 200) => route.fulfill({ status, contentType: 'application/json',
      headers: { 'Access-Control-Allow-Origin': request.headers().origin || '*', 'Access-Control-Allow-Methods': 'GET, POST, PATCH, DELETE, OPTIONS', 'Access-Control-Allow-Headers': 'authorization, content-type' },
      body: JSON.stringify(body) })
    if (request.method() === 'OPTIONS') return respond({})
    if (url.pathname === '/auth/register' || url.pathname === '/auth/login') {
      const payload = request.postDataJSON()
      authRequests.push({ path: url.pathname, payload, authorization: request.headers().authorization })
      if (payload.password !== password) return respond({ detail: 'Invalid username or password' }, 401)
      return respond({ access_token: token, token_type: 'bearer', user_id: 7, username }, url.pathname === '/auth/register' ? 201 : 200)
    }
    if (url.pathname === '/game/sessions' && request.method() === 'GET') {
      listQueries.push(url.searchParams.get('include_all'))
      return respond({ sessions: session && (url.searchParams.get('include_all') === 'true' || session.status === 'active') ? [session] : [] })
    }
    if (url.pathname === '/game/sessions/303' && request.method() === 'PATCH') {
      const payload = request.postDataJSON()
      mutations.push({ method: 'PATCH', payload })
      session = { ...session, ...payload }
      if (payload.status === 'archived') session = { ...session, is_active: false, completed_at: '2026-08-31T00:00:00Z', valuation_source: 'cash_only_session_balance' }
      return respond({ status: 'success', session })
    }
    if (url.pathname === '/game/sessions/303' && request.method() === 'DELETE') {
      mutations.push({ method: 'DELETE' })
      session = null
      return respond({ status: 'success', deleted_session_id: 303 })
    }
    if (url.pathname === '/game/sessions/303') return session ? respond({ session }) : respond({ detail: 'Session not found' }, 404)
    if (url.pathname === '/game/sessions/303/status') return respond({ ...session, days_elapsed: 0, days_remaining: 21 })
    if (url.pathname === '/game/sessions/303/analytics/performance') return respond({ starting_value: 3_000_000, current_value: 3_000_000, total_return: 0, total_return_pct: 0, snapshots: [] })
    return respond({ detail: `Unhandled onboarding request: ${request.method()} ${url.pathname}` }, 500)
  })

  await page.goto('/register')
  await page.getByRole('textbox', { name: 'Username', exact: true }).fill(username)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByLabel('Confirm Password', { exact: true }).fill('mismatch')
  await page.getByRole('button', { name: 'Register', exact: true }).click()
  await expect(page.getByRole('alert')).toHaveText('Passwords do not match.')
  expect(authRequests).toHaveLength(0)
  await page.getByLabel('Confirm Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Register', exact: true }).click()
  await expect(page).toHaveURL(/\/games$/)
  await expect(page.locator('.game-session-card')).toHaveCount(1)
  await page.getByRole('button', { name: 'Manage Focused game', exact: true }).click()
  const management = page.getByRole('dialog', { name: 'Game Management' })
  await management.getByRole('textbox', { name: 'Game name', exact: true }).fill('Renamed review')
  await management.getByRole('button', { name: 'Save name' }).click()
  await expect(management).toBeHidden()
  await expect(page.locator('.game-session-card')).toContainText('Renamed review')
  expect(mutations[0]).toEqual({ method: 'PATCH', payload: { title: 'Renamed review' } })
  await page.getByRole('button', { name: 'Manage Renamed review', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Archive game' }).click()
  const archive = page.getByRole('dialog', { name: 'Archive this game?' })
  await archive.getByRole('button', { name: 'Cancel', exact: true }).click()
  expect(mutations).toHaveLength(1)
  await page.getByRole('button', { name: 'Manage Renamed review', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Archive game' }).click()
  await page.getByRole('dialog', { name: 'Archive this game?' }).getByRole('button', { name: 'Archive game' }).click()
  const history = page.getByRole('region', { name: 'Past Games' })
  await expect(history.getByRole('heading', { name: 'Renamed review', exact: true })).toBeVisible()
  expect(mutations[1]).toEqual({ method: 'PATCH', payload: { status: 'archived' } })

  await page.getByRole('button', { name: 'Manage Renamed review', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Delete permanently', exact: true }).click()
  const deletion = page.getByRole('dialog', { name: 'Delete this game permanently?' })
  const remove = deletion.getByRole('button', { name: 'Delete permanently', exact: true })
  await expect(remove).toBeDisabled()
  await deletion.getByPlaceholder('DELETE', { exact: true }).fill('delete')
  await expect(remove).toBeDisabled()
  await deletion.getByPlaceholder('DELETE', { exact: true }).fill('DELETE')
  await remove.click()
  await expect(page.locator('.game-session-card')).toHaveCount(0)
  await expect(page).toHaveURL(/\/games$/)
  expect(mutations[2]).toEqual({ method: 'DELETE' })
  expect(listQueries.every((value) => value === 'true')).toBe(true)

  await page.locator('.app-sidebar').getByRole('button', { name: 'Log Out' }).click()
  await page.getByRole('textbox', { name: 'Username', exact: true }).fill(username)
  await page.getByLabel('Password', { exact: true }).fill('wrong-password')
  await page.getByRole('button', { name: 'Log In', exact: true }).click()
  await expect(page.getByRole('alert')).toHaveText('Invalid username or password.')
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Log In', exact: true }).click()
  await expect(page).toHaveURL(/\/games$/)
  await expect(page.locator('.game-session-card')).toHaveCount(0)
  expect(authRequests.map((request) => request.path)).toEqual(['/auth/register', '/auth/login', '/auth/login'])
  expect(authRequests.every((request) => request.authorization === undefined)).toBe(true)
})
