import { expect, test } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

const activeSession = {
  id: 101,
  title: 'Active Strategy',
  status: 'active',
  start_date: '2026-08-01T00:00:00Z',
  end_date: '2026-09-30T00:00:00Z',
  duration_days: 60,
  current_value_krw: 10_250_000,
  current_return_pct: 2.5,
  last_updated_at: '2026-08-30T12:00:00Z',
}

const archivedSession = {
  id: 202,
  title: 'Archived Review',
  status: 'archived',
  start_date: '2026-05-01T00:00:00Z',
  end_date: '2026-06-01T00:00:00Z',
  duration_days: 31,
  current_value_krw: 10_800_000,
  current_return_pct: 8,
  last_updated_at: '2026-06-01T12:00:00Z',
  completed_at: '2026-05-16T00:00:00Z',
}

const account = {
  balance_krw: 5_000_000,
  balance_usd: 3_888.8888888888887,
  total_value_krw: 10_250_000,
  daily_change_krw: 125_000,
  daily_change_pct: 1.23,
  exchange_rate: 1_350,
}

const appleHolding = {
  ticker: 'AAPL',
  name: 'Apple Inc.',
  market: 'US',
  currency: 'USD',
  sector: 'Technology',
  quantity: 1,
  avg_price: 180,
  current_price: 185,
  total_value: 185,
  unrealized_pnl: 5,
  market_cap: 2_900_000_000_000,
}

const postTradeAccount = {
  ...account,
  balance_usd: account.balance_usd - appleHolding.current_price,
}

async function seedAuthenticatedUser(page, username = 'test-user', { lang = 'en', theme } = {}) {
  await page.addInitScript(({ name, lang, theme }) => {
    const encode = (value) => btoa(JSON.stringify(value))
      .replaceAll('+', '-')
      .replaceAll('/', '_')
      .replaceAll('=', '')
    const token = `${encode({ alg: 'none', typ: 'JWT' })}.${encode({ sub: '7', username: name, exp: Math.floor(Date.now() / 1000) + 3600 })}.test`
    localStorage.setItem('stockGameToken', token)
    localStorage.setItem('lang', lang)
    if (theme) localStorage.setItem('stockGameTheme', theme)
  }, { name: username, lang, theme })
}

async function installApiFixture(page, resultOverrides = {}) {
  let purchaseComplete = false

  await page.route('http://127.0.0.1:8000/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const { pathname } = url
    const respond = (body, status = 200) => route.fulfill({
      status,
      contentType: 'application/json',
      headers: { 'Access-Control-Allow-Origin': request.headers().origin || '*' },
      body: JSON.stringify(body),
    })

    if (request.method() === 'OPTIONS') return respond({})
    if (pathname === '/game/sessions') {
      return respond({ sessions: [activeSession, archivedSession] })
    }
    if (pathname === '/game/sessions/101') return respond({ session: activeSession })
    if (pathname === '/game/sessions/202') return respond({ session: archivedSession })
    if (pathname === '/game/sessions/101/status') {
      return respond({
        ...activeSession,
        starting_balance_krw: 10_000_000,
        days_elapsed: 30,
        days_remaining: 30,
      })
    }
    if (pathname === '/game/sessions/202/status') {
      return respond({
        ...archivedSession,
        starting_balance_krw: 10_000_000,
        days_elapsed: 31,
        days_remaining: 0,
      })
    }
    if (pathname.endsWith('/summary')) return respond({})
    if (pathname === '/game/sessions/101/result') return respond({})
    if (pathname === '/game/sessions/202/result') {
      return respond({
        ...archivedSession,
        result_data_available: true,
        starting_value_krw: 10_000_000,
        ending_value_krw: 10_800_000,
        ending_value_source: 'last_snapshot',
        ending_value_as_of: '2026-06-01T12:00:00Z',
        total_return_krw: 800_000,
        total_return_pct: 8,
        final_cash_krw: 6_000_000,
        final_cash_usd: 1_000,
        trade_count: 4,
        exchange_count: 1,
        realized_pnl: { by_currency: { USD: 225 } },
        best_stock: null,
        worst_stock: null,
        final_holdings: [appleHolding],
        ...resultOverrides,
      })
    }
    if (pathname === '/game/sessions/101/analytics/performance') {
      return respond({
        starting_value: 10_000_000,
        current_value: 10_250_000,
        total_return: 250_000,
        total_return_pct: 2.5,
        snapshots: [
          { date: '2026-08-01T00:00:00Z', value: 10_000_000, holdings_value: 0 },
          { date: '2026-08-30T00:00:00Z', value: 10_250_000, holdings_value: 249_750 },
        ],
      })
    }
    if (pathname === '/game/sessions/101/analytics/by-stock') {
      return respond([{ ...appleHolding, total_value_krw: 249_750, unrealized_pnl_pct: 2.78 }])
    }
    if (pathname === '/game/sessions/101/analytics/by-sector') {
      return respond([{ sector: 'Technology', allocation_pct: 100 }])
    }
    if (pathname === '/game/sessions/101/analytics/realized') {
      return respond({ total_realized_pnl: 0 })
    }
    if (pathname.startsWith('/game/benchmark/')) {
      return respond([
        { date: '2026-08-01', change_pct: 0 },
        { date: '2026-08-30', change_pct: 1.4 },
      ])
    }
    if (pathname === '/stock/search/Apple') {
      return respond([{ ticker: 'AAPL', name_en: 'Apple Inc.', exchange: 'NASDAQ' }])
    }
    if (pathname === '/stock/AAPL') {
      return respond({
        ticker: 'AAPL',
        name: 'Apple Inc.',
        market: 'US',
        currency: 'USD',
        price: 185,
        sector: 'Technology',
        industry: 'Consumer Electronics',
      })
    }
    if (pathname === '/stock/AAPL/history') {
      return respond([
        { date: '2026-08-01T00:00:00Z', close: 178 },
        { date: '2026-08-30T00:00:00Z', close: 185 },
      ])
    }
    if (pathname === '/game/sessions/101/portfolio/account') {
      return respond(purchaseComplete ? postTradeAccount : account)
    }
    if (pathname === '/game/sessions/101/portfolio/holdings') {
      return respond(purchaseComplete ? [appleHolding] : [])
    }
    if (pathname === '/game/sessions/101/portfolio/transactions') {
      return respond([{
        id: 1,
        transaction_type: 'BUY',
        ticker: 'AAPL',
        name: 'Apple Inc.',
        currency: 'USD',
        quantity: 1,
        price: 185,
        total_amount: 185,
        realized_pnl: 0,
        created_at: '2026-08-30T12:00:00Z',
      }])
    }
    if (pathname === '/watchlist/') {
      return respond([{ ...appleHolding, price: 185 }])
    }
    if (pathname === '/watchlist/add' && request.method() === 'POST') {
      return respond({ status: 'added' })
    }
    if (pathname === '/watchlist/contains') return respond({ in_watchlist: false })
    if (pathname === '/market/popular/US') {
      return respond({
        as_of: '2026-08-31T20:00:00Z',
        stocks: [{ ...appleHolding, rank: 1, market_cap: 3_000_000_000_000, price: 185, change_pct: 1.37 }],
      })
    }
    if (pathname === '/exchange-rate') return respond({ usd_to_krw: 1_350 })
    if (pathname === '/game/sessions/101/trade/buy' && request.method() === 'POST') {
      purchaseComplete = true
      return respond({
        status: 'success',
        balance: {
          krw: postTradeAccount.balance_krw,
          usd: postTradeAccount.balance_usd,
        },
      })
    }
    if (pathname === '/game/sessions/101/trade/exchange' && request.method() === 'POST') {
      return respond({
        exchange: { from: 'KRW', to: 'USD', amount: 10_000, converted: 7.4074 },
        balance: { krw: 4_990_000, usd: 5_007.4074 },
      })
    }

    return respond({ detail: `Unhandled test request: ${request.method()} ${url.pathname}${url.search}` }, 500)
  })
}

async function expectDialogFocusTrap(page, dialog) {
  const focusable = dialog.locator(
    'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
  )
  const first = focusable.first()
  const last = focusable.last()

  await last.focus()
  await page.keyboard.press('Tab')
  await expect(first).toBeFocused()

  await first.focus()
  await page.keyboard.press('Shift+Tab')
  await expect(last).toBeFocused()
}

async function expectChartCaptureToBeStable(page) {
  const chart = page.locator('.chart-visual')
  const firstCapture = await chart.screenshot({ animations: 'disabled' })
  await page.waitForTimeout(100)
  const secondCapture = await chart.screenshot({ animations: 'disabled' })

  expect(secondCapture.equals(firstCapture)).toBe(true)
}

test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(new Date('2026-08-31T00:00:00Z'))
  await installApiFixture(page)
})

test('My Games shows localized progress until the saved games arrive', async ({ page }) => {
  await seedAuthenticatedUser(page, 'test-user', { lang: 'ko', theme: 'dark' })
  let release
  const pending = new Promise(resolve => { release = resolve })
  await page.route('**/game/sessions?include_all=true', async route => {
    await pending
    await route.fallback()
  })
  try {
    await page.goto('/games')
    const loading = page.getByRole('status').filter({ hasText: '게임 정보를 불러오는 중' })
    await expect(loading).toContainText('처음에는 시간이 조금 더 걸릴 수 있어요')
    await expect(loading.locator('.loading-track')).toBeVisible()
    release()
    await expect(page.getByText(activeSession.title).first()).toBeVisible()
    await expect(loading).toHaveCount(0)
  } finally {
    release()
  }
})

test('session detail does not move desktop navigation', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  let release
  const pending = new Promise(resolve => { release = resolve })
  await page.route('**/game/sessions/101', async route => {
    await pending
    await route.fulfill({ json: { session: { ...activeSession, title: 'LongStrategy'.repeat(6) } } })
  })
  try {
    await page.goto('/games/101')
    const links = page.locator('.sidebar-nav a')
    await links.first().waitFor()
    await page.evaluate(() => document.fonts.ready)
    const positions = () => links.evaluateAll(nodes => nodes.map(el => el.getBoundingClientRect().top))
    const before = await positions()
    release()
    await expect(page.locator('.sidebar-game-context')).toContainText('LongStrategy')
    expect(await positions()).toEqual(before)
  } finally {
    release()
  }
})

test('long Korean names keep saved prices, results and controls inside their cards', async ({ page }) => {
  await seedAuthenticatedUser(page, 'test-user', { lang: 'ko', theme: 'light' })
  await page.setViewportSize({ width: 320, height: 720 })
  const name = '한국글로벌차세대반도체산업액티브증권상장지수투자신탁 International Semiconductor Equipment Holdings Limited'
  const stock = { ...appleHolding, name, price: 185 }
  await page.route('**/watchlist/', route => route.fulfill({ json: [stock] }))
  await page.route('**/game/sessions/101/portfolio/holdings', route => route.fulfill({ json: [stock] }))
  await page.route('**/game/sessions/202/result', route => route.fulfill({ json: {
    ...archivedSession, title: '장기분산투자전략'.repeat(10), result_data_available: true,
    final_holdings: [stock], realized_pnl: { by_currency: {} },
  } }))
  for (const [path, selector] of [
    ['101/watchlist', '.watchlist-row-main'], ['101/dashboard', '.holding-row'],
    ['202', '.stock-value-row'], ['101/analytics', '.stock-controls'],
  ]) {
    await page.goto('/games/' + path)
    await page.addStyleTag({ content: 'html{font-size:200% !important}' })
    const row = page.locator(selector).first()
    await expect(row).toBeVisible()
    await page.evaluate(() => document.fonts.ready)
    expect(await row.evaluate(el => {
      const card = el.closest('.card')
      return card.scrollWidth <= card.clientWidth + 1 && document.documentElement.scrollWidth <= innerWidth
    }), path).toBe(true)
    if (selector !== '.stock-controls') await expect(row).toContainText(name)
  }
})

test('stock controls, tickers and money reflow at 320px with enlarged text', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 320, height: 720 })
  const enlarge = () => page.addStyleTag({ content: 'html{font-size:200% !important}' })
  for (const section of ['watchlist', 'market', 'analytics']) {
    await page.goto('/games/101/' + section)
    await enlarge()
    const stock = page.getByRole('button', { name: /Apple.*AAPL/ })
    await expect(stock).toBeVisible()
    if (section === 'analytics') {
      const select = page.locator('.stock-controls select')
      expect(await select.evaluate(el => {
        const rect = el.getBoundingClientRect()
        const parent = el.closest('.card').getBoundingClientRect()
        return rect.left >= parent.left + 2 && rect.right <= parent.right - 2
      })).toBe(true)
      await select.selectOption('name_asc')
      await page.getByRole('button', { name: 'Grid', exact: true }).click()
      await expect(page.locator('.interactive-card-button')).toHaveAccessibleName(/Apple.*AAPL/)
    }
  }
  for (const [section, selector] of [['exchange', '.exchange-workbench input'], ['transactions', '.transaction-meta > div']]) {
    await page.goto('/games/101/' + section)
    const target = page.locator(selector).first()
    const size = () => target.evaluate(el => parseFloat(getComputedStyle(el).fontSize))
    const normal = await size()
    await enlarge()
    expect(await size()).toBe(normal * 2)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  }
})

test('completes the core trading review flow', async ({ page }, testInfo) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/games')
  await expect(page.getByRole('heading', { name: 'My Games' })).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

  const desktopThemeToggle = page.locator('.app-sidebar').getByRole('button', { name: 'Use light theme' })
  await desktopThemeToggle.click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await expect.poll(() => page.evaluate(() => localStorage.getItem('stockGameTheme'))).toBe('light')
  await page.locator('.app-sidebar').getByRole('button', { name: 'Use dark theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

  await expect(page.locator('#main-content')).toHaveCSS('outline-style', 'none')
  await page.screenshot({ path: testInfo.outputPath('games-overview.png'), fullPage: true, animations: 'disabled' })

  await page.getByRole('link', { name: 'Create new game' }).click()
  await expect(page).toHaveURL(/\/time-machine\/new$/)
  await page.goto('/games')

  const activeCard = page.locator('.game-session-card').filter({ hasText: 'Active Strategy' })
  await expect(activeCard.getByRole('progressbar', { name: 'Game progress' })).toBeVisible()
  await expect(activeCard).toContainText('50% complete')
  await activeCard.getByRole('button', { name: 'Continue' }).click()
  await expect(page.getByRole('heading', { name: 'Current Game' })).toBeVisible()
  await expect(page.locator('.sidebar-game-context')).toContainText('Active Strategy')
  await expect(page.locator('.app-sidebar').getByRole('link', { name: 'Overview' })).toBeVisible()
  await expect(page.locator('.overview-hero')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Trade stocks' })).toBeVisible()
  await expect(page.getByRole('img', { name: /My Portfolio: 2\.50%.*S&P 500: 1\.40%/ })).toBeVisible()
  await expectChartCaptureToBeStable(page)
  await page.setViewportSize({ width: 1440, height: 1044 })
  const skipLinkState = await page.locator('.skip-link').evaluate((element) => ({
    active: document.activeElement === element,
    top: element.getBoundingClientRect().top,
  }))
  expect(skipLinkState.active).toBe(false)
  expect(skipLinkState.top).toBeLessThan(0)
  await page.screenshot({ path: testInfo.outputPath('performance-benchmark.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 1440, height: 900 })

  await page.locator('.app-sidebar').getByRole('link', { name: 'Trade' }).click()
  await expect(page.getByRole('heading', { name: 'Find your next trade' })).toBeVisible()
  const search = page.getByRole('textbox', { name: 'Search' })
  await search.fill('Apple')
  await page.getByRole('button', { name: /Apple.*View details/ }).click()
  await page.getByRole('button', { name: '+ Watchlist', exact: true }).click()
  const watchlistSuccess = page.getByRole('status').filter({ hasText: 'Apple Inc. → Watchlist' })
  await expect(watchlistSuccess).toBeVisible()
  const { watchlistFeedbackColor, accentColor } = await watchlistSuccess.evaluate((element) => {
    const probe = document.createElement('span')
    probe.style.color = 'var(--accent)'
    element.appendChild(probe)
    const colors = {
      watchlistFeedbackColor: getComputedStyle(element).color,
      accentColor: getComputedStyle(probe).color,
    }
    probe.remove()
    return colors
  })
  expect(watchlistFeedbackColor).toBe(accentColor)
  await page.getByRole('button', { name: 'Open trade ticket' }).click()

  const tradeDialog = page.getByRole('dialog', { name: 'Apple' })
  await expectDialogFocusTrap(page, tradeDialog)
  await tradeDialog.getByRole('button', { name: 'Buy', exact: true }).click()
  await tradeDialog.getByRole('button', { name: 'Confirm' }).click()
  const tradeSuccess = tradeDialog.getByText('Purchase complete')
  await expect(tradeSuccess).toBeVisible()
  await expect(tradeSuccess).toHaveAttribute('role', 'status')

  await page.locator('.app-sidebar').getByRole('link', { name: 'Portfolio' }).click()
  await expect(page.getByRole('heading', { name: 'Portfolio' })).toBeVisible()
  await expect(page.getByRole('button', { name: /Apple.*Trade/ })).toBeVisible()
  const assetHero = page.locator('.asset-hero')
  await expect(assetHero.getByText('₩10,250,000', { exact: true })).toBeVisible()
  await expect(assetHero.getByText('₩249,750', { exact: true })).toBeVisible()
  await expect(assetHero.getByText('₩5,000,000', { exact: true })).toBeVisible()
  await expect(assetHero.getByText('₩5,000,250', { exact: true })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('portfolio-summary.png'), fullPage: true, animations: 'disabled' })

  await page.locator('.app-sidebar').getByRole('link', { name: 'My Games' }).click()
  const archivedCard = page.locator('.game-session-card').filter({ hasText: 'Archived Review' })
  await expect(archivedCard).toContainText('48% complete')
  await archivedCard.getByRole('button', { name: 'View', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Archived Review' })).toBeVisible()
  await expect(page.getByText('Latest saved value')).toBeVisible()
  await expect(page.locator('time[datetime="2026-06-01T12:00:00Z"]')).toBeVisible()
  await expect(page.getByText('+8%')).toBeVisible()
})

test('keeps the authenticated shell usable on a narrow screen', async ({ page }, testInfo) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/games/101')

  await expect(page.locator('.app-sidebar')).toBeHidden()
  await expect(page.locator('.mobile-tabbar')).toBeVisible()
  await expect(page.locator('.mobile-header')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Current Game' })).toBeVisible()

  const tabs = page.locator('.mobile-tabbar .mobile-tab')
  await expect(tabs).toHaveCount(5)
  await expect(tabs.nth(1)).toContainText('Overview')
  for (const box of await tabs.evaluateAll((elements) => elements.map((element) => {
    const rect = element.getBoundingClientRect()
    return { width: rect.width, height: rect.height }
  }))) {
    expect(box.width).toBeGreaterThanOrEqual(44)
    expect(box.height).toBeGreaterThanOrEqual(44)
  }

  await page.setViewportSize({ width: 375, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: testInfo.outputPath('mobile-game-status.png'), animations: 'disabled' })
  await page.getByText('More', { exact: true }).click()
  await expect(page.locator('.mobile-more-menu').getByRole('link', { name: 'Analysis' })).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('mobile-more-menu.png'), fullPage: true, animations: 'disabled' })

  const skipLink = page.getByRole('link', { name: 'Skip to main content' })
  await skipLink.focus()
  await expect(skipLink).toBeVisible()

  await page.route('**/game/sessions?include_all=true', route => route.fulfill({
    json: { sessions: [{ ...activeSession, current_value_krw: 1_000_000_000_000 }] },
  }))
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 720 })
    await page.goto('/games')
    const amount = page.getByText('₩1,000,000,000,000', { exact: true })
    await expect(amount).toBeVisible()
    expect(await amount.evaluate(element => {
      const text = document.createRange()
      text.selectNodeContents(element)
      return text.getClientRects().length
    })).toBe(1)
  }

  await page.setViewportSize({ width: 320, height: 720 })
  await page.addStyleTag({ content: 'html { font-size: 200% }' })
  await page.getByRole('button', { name: 'Continue', exact: true }).focus()
  await page.keyboard.press('Shift+Tab')
  await expect(page.getByRole('button', { name: 'Manage Active Strategy' })).toBeFocused()
  await expect(page.getByRole('button', { name: 'Manage Active Strategy' })).toBeInViewport()

  const more = page.locator('.mobile-more > summary')
  const menu = page.locator('.mobile-more-menu')
  await page.setViewportSize({ width: 390, height: 260 })
  await more.click()
  await expect(menu).toBeInViewport({ ratio: 1 })
  await more.click()

  await page.setViewportSize({ width: 320, height: 220 })
  await more.click()
  await expect(menu.getByRole('link', { name: 'Analysis' })).toBeInViewport()
  await more.click()

  await page.setViewportSize({ width: 390, height: 220 })
  await more.focus()
  await expect(more).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(menu).toBeVisible()
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  await expect(more).toBeInViewport({ ratio: 1 })
  for (const name of ['Analysis', 'Watchlist', 'Market', 'FX Exchange', 'Transactions']) {
    await page.keyboard.press('Tab')
    const link = menu.getByRole('link', { name, exact: true })
    await expect(link).toBeFocused()
    await expect(link).toBeInViewport()
  }
  await page.keyboard.press('Tab')
  const logout = menu.getByRole('button', { name: 'Log Out' })
  await expect(logout).toBeFocused()
  await expect(logout).toBeInViewport()
})

for (const [lang, labels] of [
  ['en', { brand: 'Stock Time Machine', list: 'My Games', current: 'Current Game', resume: 'Continue', view: 'View' }],
  ['ko', { brand: '주식 타임머신', list: '내 게임', current: '현재 게임', resume: '계속하기', view: '보기' }],
]) {
  for (const theme of ['light', 'dark']) {
    test(`opens existing saved games in the shared theme in ${lang} and ${theme}`, async ({ page }) => {
      await seedAuthenticatedUser(page, 'test-user', { lang, theme })

      async function checkScreen(title) {
        const heading = page.getByRole('heading', { level: 1, name: title })
        await expect(heading).toBeVisible()
        await expect(heading).toHaveCSS('font-family', /^Pretendard/)
        await expect(page.getByRole('link', { name: labels.brand, exact: true })).toHaveAttribute('href', '/time-machine')
        await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize().width)
      }

      for (const width of [320, 390, 1440]) {
        await page.setViewportSize({ width, height: width === 320 ? 380 : 900 })
        await page.goto('/games')
        await checkScreen(labels.list)
        await page.locator('.skip-link').focus()
        await page.keyboard.press('Enter')
        await expect(page.locator('#main-content')).toBeFocused()

        const active = page.getByRole('article').filter({ hasText: activeSession.title })
        await active.getByRole('button', { name: labels.resume, exact: true }).click()
        await expect(page).toHaveURL(/\/games\/101$/)
        await checkScreen(labels.current)

        await page.getByRole('link', { name: labels.list, exact: true }).click()
        const ended = page.getByRole('article').filter({ hasText: archivedSession.title })
        await ended.getByRole('button', { name: labels.view, exact: true }).click()
        await expect(page).toHaveURL(/\/games\/202$/)
        await checkScreen(archivedSession.title)
      }
    })
  }
}

test('respects reduced motion in the authenticated route stage', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1024, height: 768 })
  await page.goto('/games/101')

  const routeStage = page.locator('.route-stage')
  await expect(routeStage).toBeVisible()
  expect(await routeStage.evaluate((element) => {
    const value = getComputedStyle(element).animationDuration
    return value.endsWith('ms') ? Number.parseFloat(value) / 1000 : Number.parseFloat(value)
  })).toBeLessThanOrEqual(0.001)
  await expect(page.getByRole('heading', { name: 'Current Game' })).toBeVisible()
})

test('keeps primary button hover and disabled text legible in both themes', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('lang', 'en'))
  await page.goto('/login')
  const button = page.getByRole('button', { name: 'Log In', exact: true })
  for (const theme of ['dark', 'light']) {
    await page.evaluate((value) => { document.documentElement.dataset.theme = value }, theme)
    for (const disabled of [false, true]) {
      await button.evaluate((element, value) => { element.disabled = value }, disabled)
      await button.hover({ force: true })
      await expect.poll(() => button.evaluate((element) => {
        const style = getComputedStyle(element)
        const channels = (value) => value.match(/[\d.]+/g).slice(0, 3).map(Number)
        const luminance = (rgb) => rgb.map((value) => {
          const channel = value / 255
          return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
        }).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0)
        const ink = luminance(channels(style.color))
        const paper = luminance(channels(style.backgroundColor))
        return (Math.max(ink, paper) + 0.05) / (Math.min(ink, paper) + 0.05)
      })).toBeGreaterThanOrEqual(4.5)
    }
  }
})

test('keeps the legacy trade dialog scrollable in a short desktop viewport', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 1024, height: 600 })
  const expectViewportDialog = async (dialog) => {
    await expect.poll(() => dialog.evaluate((element) => {
      const rect = element.getBoundingClientRect()
      return rect.top >= 0 && rect.bottom <= window.innerHeight &&
        (element.scrollHeight <= element.clientHeight || ['auto', 'scroll'].includes(getComputedStyle(element).overflowY))
    })).toBe(true)
    const lastButton = dialog.getByRole('button').last()
    await lastButton.scrollIntoViewIfNeeded()
    await expect(lastButton).toBeInViewport()
  }
  await page.goto('/games/101/search?ticker=AAPL')
  await page.getByRole('button', { name: 'Open trade ticket' }).click()
  await expectViewportDialog(page.getByRole('dialog'))
})

test('Analytics puts the minus before the won sign in both holding views', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.route('**/game/sessions/101/analytics/by-stock', route => route.fulfill({
    json: [{
      ticker: '005930.KS', name: 'Samsung Electronics', market: 'KR', currency: 'KRW',
      quantity: 10, avg_price: 110_000, current_price: 99_000, total_value: 990_000,
      total_value_krw: 990_000, unrealized_pnl: -110_000, unrealized_pnl_pct: -10,
    }],
  }))
  await page.goto('/games/101/analytics')
  const holding = page.getByRole('button', { name: '005930.KS' })
  await expect(holding).toContainText('-10% (-₩110,000)')
  await page.getByRole('button', { name: 'Grid', exact: true }).click()
  await expect(holding.getByText('-₩110,000', { exact: true })).toBeVisible()
})

test('shows complete Portfolio loss amounts at 375px', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.route('**/game/sessions/101/portfolio/holdings', (route) => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify([{ ...appleHolding, quantity: 100, avg_price: 1295, current_price: 185, total_value: 18500, unrealized_pnl: -111000 }]),
  }))
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/games/101/portfolio')
  const loss = page.getByText(/-\$111,000\.00/)
  await expect(loss).toBeVisible()
  expect(await loss.evaluate((element) => element.scrollWidth <= element.clientWidth && element.scrollHeight <= element.clientHeight)).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('keeps the allocation chart steady with reduced motion and its tooltip readable', async ({ page }) => {
  await seedAuthenticatedUser(page, 'test-user', { theme: 'dark' })
  await page.route('**/game/sessions/101/analytics/by-sector', route => route.fulfill({
    json: [{ sector: 'Technology', allocation_pct: 50 }, { sector: 'Energy', allocation_pct: 50 }],
  }))
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/games/101/analytics')
  await expect(page.getByRole('heading', { name: 'Analysis' })).toBeVisible()
  const cards = page.locator('.metric-card')
  expect(await cards.evaluateAll((elements) => elements.every((element) => Number.parseFloat(getComputedStyle(element).animationDelay) === 0))).toBe(true)
  const stockGrid = page.getByRole('button', { name: 'Grid', exact: true })
  await stockGrid.click()
  const stock = page.locator('.interactive-card-button').first()
  await stock.hover()
  await expect(stock).toHaveCSS('transform', 'none')
  const sectors = page.locator('.recharts-pie-sector')
  await expect(sectors).toHaveCount(2)
  const pie = page.locator('.chart-visual').last()
  const first = await pie.screenshot({ animations: 'disabled' })
  const second = await pie.screenshot({ animations: 'disabled' })
  expect(second.equals(first)).toBe(true)
  await sectors.nth(1).locator('path').hover()
  const tooltip = pie.locator('.recharts-tooltip-item').filter({ hasText: 'Energy' })
  await expect(tooltip).toBeVisible()
  await expect(tooltip).toHaveCSS('color', 'rgb(240, 240, 240)')
})

test('starts a newly selected workspace at the page heading', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 390, height: 600 })
  await page.route('**/game/sessions/101/portfolio/transactions', (route) => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify(Array.from({ length: 30 }, (_, id) => ({ id, ...appleHolding,
      transaction_type: 'BUY', price: 185, total_amount: 185, realized_pnl: 0,
      created_at: '2026-08-30T12:00:00Z' }))),
  }))
  await page.route('**/game/sessions/101/portfolio/holdings', (route) => route.fulfill({
    contentType: 'application/json',
    body: JSON.stringify(Array.from({ length: 20 }, (_, index) => ({ ...appleHolding, ticker: `AUDIT${index}`, name: `Holding ${index}` }))),
  }))
  await page.goto('/games/101/portfolio')
  await expect(page.locator('.portfolio-holding-row')).toHaveCount(20)
  await page.locator('.mobile-tabbar').getByText('More', { exact: true }).click()
  await page.locator('.mobile-more-menu').getByRole('link', { name: 'Transactions' }).click()
  await expect(page.locator('.transaction-row')).toHaveCount(30)
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(500)
  await page.locator('.mobile-tabbar').getByRole('link', { name: 'Portfolio' }).click()
  await expect(page.getByRole('heading', { name: 'Portfolio' })).toBeInViewport()
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
})

for (const theme of ['dark', 'light']) {
  test(`passes WCAG AA checks across workspaces and dialogs in ${theme} theme`, async ({ page }, testInfo) => {
    test.setTimeout(120_000)
    await page.addInitScript((value) => {
      localStorage.setItem('stockGameTheme', value)
      localStorage.setItem('lang', 'en')
    }, theme)
    await page.setViewportSize({ width: 1440, height: 900 })
    const audit = async (name) => {
      await page.evaluate(() => Promise.allSettled(document.getAnimations().filter(
        (animation) => Number.isFinite(animation.effect?.getComputedTiming().endTime),
      ).map((animation) => animation.finished)))
      const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze()
      await testInfo.attach(`axe-${theme}-${name}`, { body: JSON.stringify(result.violations, null, 2), contentType: 'application/json' })
      await testInfo.attach(`axe-incomplete-${theme}-${name}`, { body: JSON.stringify(result.incomplete, null, 2), contentType: 'application/json' })
      expect(result.violations, name).toEqual([])
      const contrastTargets = result.incomplete.filter((rule) => rule.id === 'color-contrast')
        .flatMap((rule) => rule.nodes.map((node) => node.target[0]))
      const contrastEvidence = await page.evaluate((selectors) => {
        const rgba = (value) => {
          const channels = value.match(/[\d.]+/g).map(Number)
          return [...channels.slice(0, 3), channels[3] ?? 1]
        }
        const composite = (top, bottom) => {
          const alpha = top[3] + bottom[3] * (1 - top[3])
          return [...top.slice(0, 3).map((value, index) => alpha ? (value * top[3] + bottom[index] * bottom[3] * (1 - top[3])) / alpha : 0), alpha]
        }
        const luminance = (color) => color.slice(0, 3).map((value) => {
          const channel = value / 255
          return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
        }).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0)
        return selectors.map((selector) => {
          const element = document.querySelector(selector)
          const style = getComputedStyle(element)
          let background = [0, 0, 0, 0]
          for (let ancestor = element; ancestor && background[3] < 1; ancestor = ancestor.parentElement) {
            background = composite(background, rgba(getComputedStyle(ancestor).backgroundColor))
          }
          background = composite(background, [255, 255, 255, 1])
          const foreground = composite(rgba(element instanceof SVGElement ? style.fill : style.color), background)
          const ink = luminance(foreground)
          const paper = luminance(background)
          return { selector, foreground, background, ratio: (Math.max(ink, paper) + 0.05) / (Math.min(ink, paper) + 0.05) }
        })
      }, contrastTargets)
      await testInfo.attach(`computed-contrast-${theme}-${name}`, { body: JSON.stringify(contrastEvidence, null, 2), contentType: 'application/json' })
      expect(contrastEvidence.every((entry) => entry.ratio >= 4.5), `${name}: supplemental SVG and symbol contrast`).toBe(true)
    }
    for (const path of ['/login', '/register']) {
      await page.goto(path)
      await expect(page.locator('.auth-submit')).toBeVisible()
      await audit(path.slice(1))
    }
    await seedAuthenticatedUser(page)
    await page.route('**/game/sessions/101/portfolio/holdings', (route) => route.fulfill({
      contentType: 'application/json', body: JSON.stringify([appleHolding]),
    }))
    await page.route('**/game/sessions/101/portfolio/account', (route) => route.fulfill({
      contentType: 'application/json', body: JSON.stringify(postTradeAccount),
    }))
    for (const section of ['', 'search', 'search?ticker=AAPL', 'portfolio', 'analytics', 'watchlist', 'market', 'exchange', 'transactions']) {
      await page.goto(`/games/101${section ? `/${section}` : ''}`)
      await expect(page.locator('.page-title')).toBeVisible()
      if (section === 'search?ticker=AAPL') await expect(page.locator('.stock-detail-card')).toBeVisible()
      await audit(section.replace('?', '-') || 'overview')
      if (section === 'search?ticker=AAPL') {
        await page.getByRole('button', { name: 'Open trade ticket' }).click()
        await expect(page.getByRole('dialog')).toBeVisible()
        await audit('trade-dialog')
        await page.keyboard.press('Escape')
      }
    }
    await page.goto('/games')
    await expect(page.getByRole('heading', { name: 'My Games' })).toBeVisible()
    await audit('games')
  })
}

for (const width of [390, 1280]) {
  test(`places dialog backdrop above navigation at ${width}px`, async ({ page }) => {
    await seedAuthenticatedUser(page)
    await page.setViewportSize({ width, height: 800 })
    await page.goto('/games/101/search?ticker=AAPL')
    await page.getByRole('button', { name: 'Open trade ticket' }).click()
    await expect(page.getByRole('dialog')).toBeVisible()
    await expect.poll(() => page.evaluate((viewportWidth) => {
      const point = viewportWidth < 1024 ? [40, window.innerHeight - 20] : [40, 40]
      return Boolean(document.elementFromPoint(...point)?.closest('.modal-overlay'))
    }, width)).toBe(true)
  })
}

test('reloads authentication state when another tab switches account or signs out', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('lang', 'en'))
  await page.goto('/login')
  const setAccount = async (targetPage, sub) => targetPage.evaluate((subject) => {
    if (subject === null) return localStorage.removeItem('stockGameToken')
    const encode = (value) => btoa(JSON.stringify(value)).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '')
    localStorage.setItem('stockGameToken', `${encode({ alg: 'none' })}.${encode({ sub: subject, exp: Date.now() / 1000 + 3600 })}.test`)
  }, sub)
  await setAccount(page, '7')
  await page.goto('/games')
  await expect(page.getByRole('heading', { name: 'My Games' })).toBeVisible()
  const otherTab = await page.context().newPage()
  await otherTab.goto('/login')
  const switched = page.waitForEvent('load')
  await setAccount(otherTab, '8')
  await switched
  await expect(page.getByRole('heading', { name: 'My Games' })).toBeVisible()
  const signedOut = page.waitForURL('**/login')
  await setAccount(otherTab, null)
  await signedOut
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'My Games' })).toHaveCount(0)
  await otherTab.close()
})

test('recovers a different workspace after a route render error', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.route('**/market/popular/US', (route) => route.fulfill({
    json: { as_of: '2026-08-31T20:00:00Z', stocks: [{ ...appleHolding, ticker: null, price: 185 }] },
  }))
  await page.goto('/games/101/market')
  await expect(page.getByText('Could not load this page')).toBeVisible()
  await page.locator('.app-sidebar').getByRole('link', { name: 'Transactions' }).click()
  await expect(page.getByRole('heading', { name: 'Transactions' })).toBeVisible()
})

test('explains the read-only demo before sending a write', async ({ page }) => {
  await seedAuthenticatedUser(page, 'demo')
  let writes = 0
  page.on('request', (request) => {
    if (request.method() === 'POST' && request.url().includes('/watchlist/add')) writes += 1
  })
  await page.goto('/games/101/search?ticker=AAPL')
  await page.getByRole('button', { name: '+ Watchlist', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Read-only demo' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Keep exploring' })).toBeFocused()
  await expect(dialog.getByRole('button', { name: 'Create an account' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  expect(writes).toBe(0)
})

test('shows all 100 ranked stocks independently in both markets on mobile', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 390, height: 844 })
  let krRequests = 0
  await page.route('**/market/popular/KR/reference', route => route.abort())
  await page.route('**/market/popular/*', async (route) => {
    const kr = route.request().url().endsWith('/KR')
    if (kr) {
      krRequests += 1
      if (krRequests === 1) {
        return route.fulfill({ status: 503, body: 'Service Unavailable' })
      }
      if (krRequests === 2) {
        await page.clock.setFixedTime(new Date('2026-08-31T00:00:59Z'))
      }
      if (krRequests === 3) {
        await page.clock.setFixedTime(new Date('2026-08-31T00:01:58.500Z'))
      }
      if (krRequests <= 3) {
        return route.fulfill({ status: 503, json: { detail: 'Market ranking refresh is in progress' } })
      }
    }
    return route.fulfill({
      json: {
        as_of: '2026-08-31T20:00:00Z',
        is_reference: kr,
        stocks: Array.from({ length: 100 }, (_, i) => ({
          ticker: `${kr ? 'K' : 'U'}${i}`,
          name: `${kr ? 'Korean' : 'US'} company ${i + 1}`,
          currency: kr ? 'KRW' : 'USD',
          market_cap: (100 - i) * 1_000_000_000,
          rank: i + 1, price: 2300, change_pct: 1.2,
        })),
      },
    })
  })
  await page.goto('/games/101/market')
  await expect(page.getByRole('heading', { name: 'Largest Companies by Market Cap' })).toBeVisible()
  await expect(page.locator('.market-ranked-stock')).toHaveCount(100)
  await expect(page.locator('.market-ranked-stock').last()).toContainText('US company 100')
  await expect(page.locator('.market-ranked-stock').first()).toHaveCSS('display', 'grid')
  await expect(page.getByText(/^Quotes as of/)).toBeVisible()
  await page.getByRole('button', { name: 'Korea', exact: true }).click()
  await expect(page.locator('.market-ranked-stock').last()).toContainText('Korean company 100', { timeout: 15000 })
  await expect(page.locator('.market-ranked-stock')).toHaveCount(100)
  await expect(page.getByText(/^Reference snapshot from/)).toBeVisible()
  await expect(page.locator('.market-ranked-stock').first()).toHaveCSS('display', 'grid')
  await expect(page.getByRole('button', { name: /View details/ })).toHaveCount(0)
  expect(krRequests).toBe(4)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390)
})

test('shows the dated reference while Yahoo is slow and replaces it with available quotes', async ({ page }) => {
  await seedAuthenticatedUser(page)
  const stock = { ...appleHolding, rank: 1, price: 185, change_pct: 1.37 }
  const live = { as_of: '2026-12-01T21:00:00Z', stocks: [stock] }
  const reference = { ...live, as_of: '2026-11-30T21:00:00Z', is_reference: true }
  const { promise, resolve } = Promise.withResolvers()
  await page.route('**/market/popular/US', async route => {
    await promise
    await route.fulfill({ json: live })
  })
  await page.route('**/market/popular/US/reference', route => route.fulfill({ json: reference }))

  try {
    await page.goto('/games/101/market')
    await expect(page.getByText(/^Reference snapshot from/)).toBeVisible({ timeout: 10000 })
    await expect(page.locator('.market-ranked-stock')).toContainText('Apple')
    await expect(page.getByRole('button', { name: /Apple.*View details/ })).toHaveCount(0)
  } finally {
    resolve()
  }
  await expect(page.getByText(/^Quotes as of/)).toBeVisible()
  await expect(page.getByRole('button', { name: /Apple.*View details/ })).toBeVisible()
})

test('falls back to the dated reference after a fast ranking failure', async ({ page }) => {
  await seedAuthenticatedUser(page)
  const stocks = [{ ...appleHolding, rank: 1, price: 185 }]
  const stalled = Promise.withResolvers()
  let provider = 'unavailable'
  await page.route('**/market/popular/US', async route => {
    if (provider === 'stalled') {
      await stalled.promise
      return route.abort().catch(() => {})
    }
    if (provider === 'unavailable') return route.abort()
    return route.fulfill({ json: { as_of: '2026-12-01T21:00:00Z', stocks } })
  })
  await page.route('**/market/popular/US/reference', route => route.fulfill({
    json: { as_of: '2026-11-30T21:00:00Z', is_reference: true, stocks },
  }))
  await page.goto('/games/101/market')
  await expect(page.getByText(/^Reference snapshot from/)).toBeVisible()
  await expect(page.locator('.market-ranked-stock')).toContainText('Apple')
  await page.clock.install({ time: new Date() })
  const retry = page.getByRole('button', { name: 'Try again', exact: true })
  try {
    provider = 'stalled'
    await retry.click()
    await expect(page.getByText(/^Reference snapshot from/)).toBeVisible()
    await expect(retry).toHaveCount(0)
    await page.clock.fastForward(91_000)
    await expect(retry).toBeEnabled()
  } finally {
    stalled.resolve()
  }
  provider = 'available'
  await retry.click()
  await expect(page.getByText(/^Quotes as of/)).toBeVisible()
})

for (const failureTiming of ['immediate', 'delayed']) {
  test(`retries the reference after an initial ${failureTiming} failure`, async ({ page }) => {
    await seedAuthenticatedUser(page)
    const primary = Promise.withResolvers()
    let referenceAttempts = 0
    await page.route('**/market/popular/US', async route => {
      await primary.promise
      await route.abort().catch(() => {})
    })
    await page.route('**/market/popular/US/reference', async route => {
      referenceAttempts += 1
      if (referenceAttempts === 1) {
        await route.abort()
        primary.resolve()
        return
      }
      await route.fulfill({
        json: { as_of: '2026-11-30T21:00:00Z', is_reference: true, stocks: [{ ...appleHolding, rank: 1, price: 185 }] },
      })
    })

    if (failureTiming === 'immediate') primary.resolve()

    try {
      await page.goto('/games/101/market')
      await expect(page.getByText(/^Reference snapshot from/)).toBeVisible({ timeout: 10000 })
      expect(referenceAttempts).toBe(2)
    } finally {
      primary.resolve()
    }
  })
}

test('keeps malformed session deep links recoverable through My Games', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await page.route('**/game/sessions/%', (route) => route.fulfill({
    status: 404, contentType: 'application/json', body: JSON.stringify({ detail: 'Session not found' }),
  }))
  await page.goto('/games')
  await expect(page.getByRole('heading', { name: 'My Games' })).toBeVisible()
  await page.evaluate(() => {
    window.history.pushState({}, '', '/games/%')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  await expect(page.getByRole('heading', { name: 'Game not found' })).toBeVisible()
  await page.locator('#main-content').getByRole('link', { name: 'My Games' }).click()
  await expect(page.getByRole('heading', { name: 'My Games' })).toBeVisible()
})

test('captures Korean light workspaces and compact review screens', async ({ page }, testInfo) => {
  await seedAuthenticatedUser(page)
  await page.addInitScript(() => {
    localStorage.setItem('lang', 'ko')
    localStorage.setItem('stockGameTheme', 'light')
  })
  await page.route('**/game/sessions/101/portfolio/holdings', (route) => route.fulfill({
    contentType: 'application/json', body: JSON.stringify([appleHolding]),
  }))
  await page.route('**/game/sessions/101/portfolio/account', (route) => route.fulfill({
    contentType: 'application/json', body: JSON.stringify(postTradeAccount),
  }))
  expect(postTradeAccount.balance_krw + postTradeAccount.balance_usd * account.exchange_rate + appleHolding.total_value * account.exchange_rate)
    .toBeCloseTo(postTradeAccount.total_value_krw, 2)
  await page.setViewportSize({ width: 1440, height: 900 })
  for (const section of ['portfolio', 'analytics', 'watchlist', 'market']) {
    await page.goto(`/games/101/${section}`)
    await expect(page.locator('.page-title')).toBeVisible()
    if (section === 'portfolio') {
      await expect(page.locator('.asset-total')).toHaveText('₩10,250,000')
      await expect(page.locator('.asset-break').getByText('₩5,000,250', { exact: true })).toBeVisible()
      await expect(page.locator('.asset-break').getByText('₩249,750', { exact: true })).toBeVisible()
    }
    await page.screenshot({ path: testInfo.outputPath(`ko-light-${section}.png`), fullPage: true, animations: 'disabled' })
  }
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/games/101/portfolio')
  await expect(page.locator('.portfolio-holding-row')).toHaveCount(1)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: testInfo.outputPath('ko-light-mobile-portfolio.png'), fullPage: true, animations: 'disabled' })
  await page.goto('/games/101/search?ticker=AAPL')
  await page.getByRole('button', { name: '거래 창 열기' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('ko-light-mobile-trade-dialog.png'), animations: 'disabled' })
  await page.goto('/login')
  await expect(page.getByText('비밀번호: demo1234')).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('ko-light-mobile-login.png'), fullPage: true, animations: 'disabled' })
})

test('distinguishes demo maintenance sign-in from the standard login link', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('lang', 'ko'))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/login?mode=demo-maintenance')

  await expect(page.getByRole('heading', { name: '데모 관리' })).toBeVisible()
  await expect(page.getByRole('button', { name: '로그인', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: '로그인', exact: true })).toHaveCount(0)
  await page.getByRole('link', { name: '일반 로그인 화면으로', exact: true }).click()
  await expect(page).toHaveURL('/login')
  await expect(page.getByRole('heading', { name: '다시 오신 것을 환영해요' })).toBeVisible()
  await page.goBack()
  const standardLogin = page.getByRole('link', { name: '일반 로그인 화면으로', exact: true })
  await expect(standardLogin).toBeVisible()
  await standardLogin.focus()
  await page.goForward()
  await expect(page.getByRole('main')).toBeFocused()
})

test('keeps the opening and sign-in connected when no periods are available', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('lang', 'en')
    localStorage.setItem('stockGameHistoricalGuideSeen', '1')
  })
  await page.route('**/historical-games/windows', route => route.fulfill({
    json: { windows: [] },
    headers: { 'Access-Control-Allow-Origin': '*' },
  }))
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/')

  expect(await page.evaluate(() => localStorage.getItem('stockGameToken'))).toBeNull()
  await expect(page.getByRole('heading', { name: 'No playable periods yet' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'How to play' })).toHaveCount(1)
  await page.getByRole('button', { name: 'Use light theme' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')

  await page.setViewportSize({ width: 390, height: 844 })
  const brand = page.getByRole('link', { name: 'Stock Time Machine' })
  const before = await brand.boundingBox()
  await page.getByRole('link', { name: 'Log In' }).click()
  await expect(page.getByRole('heading', { name: 'Welcome back', level: 1 })).toBeVisible()
  await expect(page.getByRole('main')).toBeFocused()
  await expect(page.getByRole('button', { name: 'Use dark theme' })).toBeVisible()
  await expect(page.getByText('Read-only demo account', { exact: true })).toBeVisible()
  await expect(page.getByText('Password: demo1234', { exact: true })).toBeVisible()
  expect(await brand.boundingBox()).toEqual(before)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await brand.click()
  await expect(page.getByRole('heading', { name: 'No playable periods yet' })).toBeVisible()
  await page.getByRole('link', { name: 'Time Machine saves' }).click()
  await page.getByRole('link', { name: 'Existing account games' }).click()
  await expect(page).toHaveURL('/login')
  await expect(page.getByRole('main')).toBeFocused()
})

test('keeps secondary workspaces clear and connected', async ({ page }, testInfo) => {
  await seedAuthenticatedUser(page)
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/games/101/analytics')

  await expect(page.getByRole('heading', { name: 'Analysis' })).toBeVisible()
  await expect(page.getByText('Decision review', { exact: true })).toBeVisible()

  await page.locator('.app-sidebar').getByRole('link', { name: 'Watchlist' }).click()
  await expect(page.getByRole('heading', { name: 'Watchlist' })).toBeVisible()

  await page.locator('.app-sidebar').getByRole('link', { name: 'Market' }).click()
  await expect(page.getByRole('heading', { name: 'Largest Companies by Market Cap' })).toBeVisible()
  const marketRow = page.getByRole('button', { name: /Apple.*View details/ })
  await expect(marketRow.getByText('1', { exact: true })).toBeVisible()

  await page.locator('.app-sidebar').getByRole('link', { name: 'FX Exchange' }).click()
  await expect(page.getByRole('heading', { name: 'Currency Exchange' })).toBeVisible()
  await page.getByRole('spinbutton', { name: 'Amount' }).fill('10000')
  await page.getByRole('button', { name: 'Exchange', exact: true }).click()
  const exchangeSuccess = page.getByText('Exchanged ₩10,000 → $7.41')
  await expect(exchangeSuccess).toBeVisible()
  await expect(exchangeSuccess).toHaveAttribute('role', 'status')

  await page.locator('.app-sidebar').getByRole('link', { name: 'Transactions' }).click()
  await expect(page.getByRole('heading', { name: 'Transactions' })).toBeVisible()
  await expect(page.getByText('1 recorded action')).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: testInfo.outputPath('secondary-workspace.png'), fullPage: true, animations: 'disabled' })
})


test('session stock navigation keeps Market and Watchlist trades in the selected game', async ({ page }) => {
  await seedAuthenticatedUser(page)
  for (const workspace of ['market', 'watchlist']) {
    await page.goto(`/games/101/${workspace}`)
    await page.getByRole('button', { name: /Apple.*View details/ }).click()
    await expect(page).toHaveURL(/\/games\/101\/search\?ticker=AAPL$/)
    await expect(page.getByRole('button', { name: 'Open trade ticket' })).toBeVisible()
  }
})

test('keeps the newest stock search results when an earlier response arrives late', async ({ page }) => {
  await seedAuthenticatedUser(page)
  let releaseEarlier
  let earlierFinished
  const finished = new Promise((resolve) => { earlierFinished = resolve })
  await page.route('**/stock/search/Apple', async (route) => {
    await new Promise((resolve) => { releaseEarlier = resolve })
    await route.fulfill({ json: [{ ticker: 'AAPL', name: 'Apple', exchange: 'NASDAQ' }] })
    earlierFinished()
  })
  await page.route('**/stock/search/Microsoft', (route) => route.fulfill({
    json: [{ ticker: 'MSFT', name: 'Microsoft', exchange: 'NASDAQ' }],
  }))
  await page.goto('/games/101/search')
  const search = page.getByRole('textbox', { name: 'Search' })
  await search.fill('Apple')
  await expect.poll(() => Boolean(releaseEarlier)).toBe(true)
  const progress = page.getByRole('status').filter({ hasText: 'Loading…' })
  await expect(progress.locator('.loading-track')).toBeVisible()
  await expect(page.locator('.game-loading')).toHaveCount(0)
  await search.fill('Microsoft')
  const microsoft = page.getByRole('button', { name: /Microsoft.*View details/ })
  await expect(microsoft).toBeVisible()
  await expect(progress).toHaveCount(0)
  const earlierResponse = page.waitForResponse('**/stock/search/Apple')
  releaseEarlier()
  await finished
  await (await earlierResponse).finished()
  await expect(microsoft).toBeVisible()
  await expect(page.getByRole('button', { name: /Apple.*View details/ })).toHaveCount(0)
})

for (const [lang, theme, missing] of [['ko', 'dark', '확인 불가'], ['en', 'light', 'Unavailable']]) {
  test(`preserves saved results without starting FX in ${lang}`, async ({ page }) => {
    await seedAuthenticatedUser(page, 'test-user', { lang, theme })
    await installApiFixture(page, {
      starting_value_krw: null,
      total_return_krw: null,
      total_return_pct: null,
      ending_value_source: 'session_final_value',
      ending_value_as_of: null,
    })
    await page.goto('/games/202')
    const grid = page.locator('.metric-grid').first()
    await expect(grid.getByText(missing, { exact: true })).toHaveCount(3)
    await expect(grid).toContainText('₩10,800,000')
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 844 })
      await expect(grid).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width)
    }
  })
}

test('missing FX never turns USD holdings or cash into zero won', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await installApiFixture(page)
  await page.route('**/game/sessions/101/portfolio/account', route => route.fulfill({
    json: { ...account, exchange_rate: null, valuation_available: false, total_value_krw: null,
      daily_change_krw: null, daily_change_pct: null },
  }))
  await page.route('**/game/sessions/101/portfolio/holdings', route => route.fulfill({ json: [appleHolding] }))
  for (const screen of ['dashboard', 'portfolio']) {
    await page.goto('/games/101/' + screen)
    const amounts = page.locator('.asset-break .v')
    await expect(amounts.nth(0)).toHaveText('₩0')
    await expect(amounts.nth(1)).toHaveText('Unavailable')
    await expect(amounts.nth(2)).toHaveText('₩5,000,000')
    await expect(amounts.nth(3)).toHaveText('Unavailable')
    await page.getByRole('button', { name: '$', exact: true }).click()
    await expect(amounts.nth(1)).toHaveText('$185.00')
    await expect(amounts.nth(3)).toHaveText('$3,888.89')
  }
})

test('missing starting FX suppresses the return chart until retry succeeds', async ({ page }) => {
  await seedAuthenticatedUser(page)
  await installApiFixture(page)
  await page.route('**/game/sessions/101/status', route => route.fulfill({
    json: { ...activeSession, current_value_krw: null, current_return_pct: null },
  }), { times: 1 })
  await page.route('**/game/sessions/101/analytics/performance', route => route.fulfill({
    json: { starting_value: null, valuation_available: false, snapshots: [
      { date: '2026-08-01', value: 100 }, { date: '2026-08-30', value: 120 },
    ] },
  }), { times: 1 })
  await page.goto('/games/101')
  await expect(page.getByText(/Some market prices are unavailable/)).toBeVisible()
  await expect(page.locator('.chart-visual')).toHaveCount(0)
  await expect(page.locator('.overview-hero-value')).toHaveText('Unavailable')
  await page.getByRole('button', { name: /retry|try again/i }).click()
  await expect(page.locator('.overview-hero-value')).toHaveText('₩10,250,000')
  await expect(page.locator('.overview-return')).toContainText('+2.5%')
  await expect(page.locator('.chart-visual').first()).toBeVisible()
})

test('the shared demo opens saved games without offering creation', async ({ page }) => {
  await seedAuthenticatedUser(page, 'demo')
  await page.addInitScript(() => {
    window.addEventListener('product-action', event => {
      document.documentElement.dataset.demoEvent = event.detail
    })
  })
  await page.goto('/games')
  await expect(page.locator('html')).toHaveAttribute('data-demo-event', 'demo_loaded')
  await expect(page.locator('a[href="/time-machine/new"]')).toHaveCount(0)
})

test('visitors can reach the demo guide after the welcome page loads', async ({ page }) => {
  await page.goto('/time-machine')
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.locator('.entry-nav a[href^="/guide.html"]').click()
  await expect(page.getByRole('heading', { level: 1 })).toContainText('demo funds')
})

test('an empty demo does not suggest starting a game', async ({ page }) => {
  await seedAuthenticatedUser(page, 'demo')
  await page.route(url => url.pathname === '/game/sessions', route => route.fulfill({ json: { sessions: [] } }))
  await page.goto('/games')
  await expect(page.getByText('No active games')).toBeVisible()
  await expect(page.getByText(/start a new game/i)).toHaveCount(0)
})

for (const [lang, width, indexText, stockText, retry] of [
  ['ko', 375, '지수 데이터를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.', '종목을 찾을 수 없어요', '다시 시도'],
  ['en', 1280, 'Index data is unavailable right now. Please try again shortly.', 'Stock not found', 'Try again'],
]) {
  test(`a missing index and an unknown stock are explained in ${lang} at ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 })
    await seedAuthenticatedUser(page, 'test-user', { lang })
    let available = false
    await page.route('**/game/benchmark/**', (route) => (available ? route.fallback() : route.fulfill({
      status: 503, json: { detail: 'Benchmark data unavailable' },
    })))
    await page.route('**/stock/ZZZZ', (route) => route.fulfill({ status: 404, json: { detail: 'Stock not found' } }))

    await page.goto('/games/101')
    const alert = page.getByRole('alert').filter({ hasText: indexText })
    await expect(alert).toBeVisible()
    await expect(page.getByRole('img', { name: /2\.50%/ })).toBeVisible()
    await alert.scrollIntoViewIfNeeded()
    await page.screenshot({ path: testInfo.outputPath('index-unavailable.png'), animations: 'disabled' })
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    available = true
    await alert.getByRole('button', { name: retry }).click()
    await expect(alert).toHaveCount(0)
    await expect(page.getByRole('img', { name: /1\.40%/ })).toBeVisible()

    await page.goto('/games/101/search?ticker=ZZZZ')
    await expect(page.getByText(stockText)).toBeVisible()
    await page.screenshot({ path: testInfo.outputPath('stock-unknown.png'), animations: 'disabled' })
  })
}
