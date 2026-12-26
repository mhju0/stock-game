import { expect, test } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { installHistoricalFixture } from './historical-fixture'

const routes = [
  ['', 'welcome'], ['/games', 'games'], ['/new?era=imf', 'setup'],
  ['/games/23', 'play'], ['/games/23/market', 'market'],
  ['/games/23/stock/000001', 'stock'], ['/games/23/order/000001', 'order'],
  ['/games/23/portfolio', 'portfolio'], ['/games/24', 'result'],
  ['/records', 'records'], ['/daily', 'daily'], ['/games/23/god', 'god'], ['/settings', 'settings'],
]
const views = [
  ['320', 320, 720], ['390', 390, 844], ['desktop', 1280, 800],
  ['text200', 320, 720], ['zoom200', 640, 400],
]
const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']

// Each test installs its own page-scoped fixture, so the matrix can spread
// across workers. One test per view keeps each near 13 s, so no worker is left
// finishing a long one while the others sit idle.
test.describe.configure({ mode: 'parallel' })

for (const lang of ['ko', 'en']) {
  for (const theme of ['light', 'dark']) {
    for (const [view, width, height] of views) {
      test(`historical accessibility matrix: ${lang} ${theme} ${view}`, async ({ page }, testInfo) => {
        test.setTimeout(180_000)
        await installHistoricalFixture(page, { lang, theme })
        const errors = []
        page.on('pageerror', error => errors.push(error.message))
        await page.setViewportSize({ width, height })
        for (const [url, label] of routes) {
          await test.step(label, async () => {
            await page.goto(`/time-machine${url}`)
            // toBeVisible() rechecks at growing intervals and often waits half a second too long.
            const heading = page.getByRole('main').getByRole('heading', { level: 1 })
            await expect.poll(() => heading.isVisible(), { intervals: [50] }).toBe(true)
            if (view === 'text200') await page.addStyleTag({ content: 'html{font-size:200% !important}' })
            await page.evaluate(() => document.fonts.ready)
            const dimensions = await page.evaluate(() => ({
              available: innerWidth, width: document.documentElement.scrollWidth,
            }))
            expect.soft(dimensions.width, `${view} ${label} horizontal reflow`).toBeLessThanOrEqual(dimensions.available)
            const axe = await new AxeBuilder({ page }).withTags(tags).analyze()
            expect.soft(axe.violations.map(violation => ({
              id: violation.id, nodes: violation.nodes.map(node => node.target),
            })), `${view} ${label} accessibility`).toEqual([])
            if (view === '390' || view === 'desktop') {
              await page.screenshot({ path: testInfo.outputPath(`${label}-${view}.png`), animations: 'disabled' })
            }
          })
        }
        expect(errors).toEqual([])
      })
    }
  }
}

test('enlarged setup exposes the selected dates and every focused cash preset', async ({ page }) => {
  await installHistoricalFixture(page, { theme: 'dark' })
  await page.route('**/historical-games/windows', route => route.fulfill({ json: { windows: [
    { id: 9, market: 'KR', currency: 'KRW', start_date: '1997-11-03', end_date: '1999-04-30' },
    { id: 10, market: 'KR', currency: 'KRW', start_date: '1997-10-01', end_date: '2000-01-31' },
  ] } }))
  await page.setViewportSize({ width: 320, height: 720 })
  await page.goto('/time-machine/new?era=imf')
  await page.addStyleTag({ content: 'html{font-size:200% !important}' })
  const market = page.getByRole('combobox', { name: 'Market and currency' })
  await expect(market).toHaveAccessibleDescription(/Nov 3, 1997.*Apr 30, 1999/)
  await market.selectOption('10')
  await expect(market).toHaveAccessibleDescription(/Oct 1, 1997.*Jan 31, 2000/)
  await expect(page.locator('#fund-period')).toBeVisible()
  await expect(page.locator('.tm-period-market')).toBeVisible()
  await expect(page.locator('.tm-period-market')).toHaveText('Korea · KRW')
  await page.getByLabel('Fund name').focus()
  await page.keyboard.press('Tab')
  await page.keyboard.press('Tab')
  const presets = page.locator('.tm-actions button')
  for (const [index, key] of [[0, 'Tab'], [1, 'Tab'], [2, 'Tab'], [1, 'Shift+Tab'], [0, 'Shift+Tab']]) {
    const preset = presets.nth(index)
    await page.keyboard.press(key)
    await expect(preset).toBeFocused()
    await expect.poll(() => preset.evaluate(el => {
      const r = el.getBoundingClientRect()
      return [r.left + 5, r.left + r.width / 2, r.right - 5]
        .every(x => el.contains(document.elementFromPoint(x, r.top + r.height / 2)))
    })).toBe(true)
  }
})

test('a large historical quote leaves room for the security and share count', async ({ page }) => {
  await installHistoricalFixture(page, { lang: 'ko' })
  await page.setViewportSize({ width: 320, height: 720 })
  const name = '한국글로벌차세대반도체산업액티브증권상장지수투자신탁 International Semiconductor Equipment Holdings Limited'
  await page.route('**/historical-games/23', route => route.fulfill({ json: {
    id: 23, title: 'Fund', status: 'active', currency: 'KRW', date: '1997-11-03',
    holdings: [{ symbol: '000001', name, quantity: 12345678, value: 669753031500, cost: 650000000000 }],
    trades: [{ name, quantity: 12345678, kind: 'buy', total: 650000000000 }],
  } }))
  await page.goto('/time-machine/games/23/portfolio')
  await page.addStyleTag({ content: 'html{font-size:200% !important}' })
  const rows = page.locator('.tm-row')
  await expect(rows).toHaveCount(2)
  // The two boxes are read one after the other, so the web font must not arrive between them.
  await page.evaluate(() => document.fonts.ready)
  for (const row of await rows.all()) {
    const identity = await row.locator(':scope > span').first().boundingBox()
    const value = await row.locator(':scope > span').last().boundingBox()
    expect(identity.width).toBeGreaterThan(180)
    expect(value.y).toBeGreaterThanOrEqual(identity.y + identity.height)
  }
})

test('the setup action does not cover keyboard focus in long or short viewports', async ({ page }) => {
  await installHistoricalFixture(page)
  for (const viewport of [{ width: 390, height: 844 }, { width: 640, height: 400 }]) {
    await page.setViewportSize(viewport)
    await page.goto('/time-machine/new?era=imf')
    const preset = page.getByRole('button', { name: '₩10,000,000' })
    await preset.focus()
    await expect(preset).toBeFocused()
    expect(await preset.evaluate(element => {
      const rect = element.getBoundingClientRect()
      const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2)
      return hit === element || element.contains(hit)
    })).toBe(true)
  }
})

for (const [lang, theme, panel, gain, loss] of [
  ['ko', 'light', 'rgb(255, 255, 255)', '#af2128', '#1057ac'],
  ['en', 'dark', 'rgb(30, 30, 30)', '#81d29a', '#ff8789'],
]) {
  test(`neutral brand and results with localized market colors: ${lang} ${theme}`, async ({ page }) => {
    await installHistoricalFixture(page, { lang, theme })
    await page.goto('/time-machine/games/24')
    const poster = page.locator('.tm-poster')
    await expect(poster).toHaveCSS('background-color', panel)
    const colors = await poster.evaluate(el => {
      const style = getComputedStyle(el)
      return ['--tm-up', '--tm-down'].map(key => style.getPropertyValue(key).trim())
    })
    expect(colors).toEqual([gain, loss])
    const icon = await page.locator('link[rel="icon"]').evaluate(el => el.href)
    await expect(page.locator('.stock-mark:visible').first()).toHaveCSS('background-image', `url("${icon}")`)
  })
}
