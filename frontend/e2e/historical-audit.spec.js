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

// Each test installs its own page-scoped fixture, so the four ~70 s matrix
// tests can spread across workers instead of serializing the whole run.
test.describe.configure({ mode: 'parallel' })

for (const lang of ['ko', 'en']) {
  for (const theme of ['light', 'dark']) {
    test(`historical accessibility matrix: ${lang} ${theme}`, async ({ page }, testInfo) => {
      test.setTimeout(180_000)
      await installHistoricalFixture(page, { lang, theme })
      const errors = []
      page.on('pageerror', error => errors.push(error.message))
      for (const [view, width, height] of views) {
        await page.setViewportSize({ width, height })
        for (const [url, label] of routes) {
          await test.step(`${view}: ${label}`, async () => {
            await page.goto(`/time-machine${url}`)
            await expect(page.getByRole('main').getByRole('heading', { level: 1 })).toBeVisible()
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
      }
      expect(errors).toEqual([])
    })
  }
}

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
