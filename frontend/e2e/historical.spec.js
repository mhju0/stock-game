import { expect, test } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { installHistoricalFixture } from './historical-fixture'

test('plays the historical guest loop and restores the run on reload', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const commands = await installHistoricalFixture(page, { guest: false, guide: true })
  await page.goto('/')
  await expect(page.getByRole('dialog', { name: 'How to play' })).toBeVisible()
  await page.getByRole('button', { name: 'Close guide' }).click()
  await expect(page.getByRole('main')).toBeFocused()
  await page.getByRole('link', { name: 'Start on this date' }).click()
  await expect(page).toHaveURL(/\/time-machine\/new/)
  await page.getByRole('button', { name: 'Start the game' }).click()
  await page.getByRole('link', { name: 'Open Market' }).click()
  await page.getByRole('link', { name: /Fixture Electronics/ }).click()
  await expect(page.getByText('Jun 11, 1975')).toBeVisible()
  await page.getByRole('link', { name: 'Place order' }).click()
  await page.getByLabel('Number of shares').fill('2')
  await page.getByRole('button', { name: 'Confirm buy' }).click()
  await expect(page.getByRole('heading', { name: 'Portfolio' })).toBeVisible()
  await page.reload()
  await expect(page.getByText('2 shares', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Next day' }).click()
  await expect(page.getByText('Nov 4, 1997').first()).toBeVisible()
  await page.getByRole('button', { name: 'End game' }).click()
  await page.getByRole('button', { name: 'Save result' }).click()
  await expect(page.getByRole('heading', { name: 'Result' })).toBeVisible()
  await expect(page.locator('.tm-poster')).toBeVisible()
  expect(commands.map(command => command.body.kind)).toEqual(['buy', 'advance', 'finish'])
  expect(new Set(commands.map(command => command.key)).size).toBe(3)
})

async function delayOpeningWindows(page, response) {
  await installHistoricalFixture(page)
  let releaseWindows
  const windowsReady = new Promise(resolve => { releaseWindows = resolve })
  await page.route('**/historical-games/windows', async route => {
    await windowsReady
    if (response) await route.fulfill(response)
    else await route.fallback()
  })
  return releaseWindows
}

test('the opening bar stays visible at large text until the game data arrives', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 })
  const release = await delayOpeningWindows(page)
  try {
    await page.goto('/')
    await page.addStyleTag({ content: 'html{font-size:200% !important}' })
    const status = page.getByRole('status').filter({ hasText: 'The first load' })
    const track = status.locator('.loading-track')
    await expect(track).toBeInViewport({ ratio: 1 })
    await expect(track.locator('span')).toHaveCSS('animation-iteration-count', 'infinite')
    await page.emulateMedia({ reducedMotion: 'reduce' })
    await expect(track.locator('span')).toHaveCSS('animation-name', 'none')
    await expect(status).toContainText('Loading game information')
    release()
    await expect(page.locator('.tm-start-grid')).toBeVisible()
    await expect(status).toHaveCount(0)
  } finally {
    release()
  }
})

for (const width of [390, 1440]) {
  test(`keeps account and saves tap targets still while periods arrive at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    const release = await delayOpeningWindows(page)
    const links = ['Log In', 'Time Machine saves'].map(name => page.getByRole('link', { name, exact: true }))
    try {
      await page.goto('/time-machine')
      await links[0].waitFor()
      await page.evaluate(() => document.fonts.ready)
      const positions = await Promise.all(links.map(link => link.boundingBox()))
      release()
      await expect(page.locator('.tm-start-grid')).toBeVisible()
      for (const [i, link] of links.entries()) {
        const { x, y, width, height } = positions[i]
        expect(await link.evaluate((el, point) => el.contains(document.elementFromPoint(...point)),
          [x + width / 2, y + height / 2])).toBe(true)
        expect(await link.boundingBox()).toEqual(positions[i])
      }
    } finally {
      release()
    }
  })
}

test('returns to the same guide button when the opening becomes playable', async ({ page }) => {
  const releaseWindows = await delayOpeningWindows(page)
  await page.goto('/time-machine')
  const guide = page.getByRole('button', { name: 'How to play', exact: true })
  try {
    await guide.click()
    const dialog = page.getByRole('dialog', { name: 'How to play' })
    await expect(dialog).toBeVisible()
    releaseWindows()
    await expect(page.locator('.tm-start-grid')).toBeVisible()
    await dialog.getByRole('button', { name: 'Close guide' }).click()
    await expect(guide).toBeFocused()
  } finally {
    releaseWindows()
  }
})

for (const name of ['Log In', 'Time Machine saves']) {
  test(`keeps ${name} in view as periods load and restores opening focus on Back`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 600 })
    const releaseWindows = await delayOpeningWindows(page)
    try {
      await page.goto('/time-machine')
      const link = page.getByRole('link', { name, exact: true })
      await link.focus()
      releaseWindows()
      const start = page.getByRole('link', { name: 'Start on this date' })
      await expect(start).toBeVisible()
      await expect(link).toBeFocused()
      await expect(link).toBeInViewport()
      await page.getByRole('link', { name: 'Skip to main content' }).focus()
      await page.keyboard.press('Enter')
      await expect(page).toHaveURL(/#entry-main$/)
      await expect(page.getByRole('main')).toBeFocused()
      await start.click()
      await expect(page.getByRole('heading', { name: 'Start your fund' })).toBeVisible()
      await page.goBack()
      await expect(page).toHaveURL(/#entry-main$/)
      await expect(start).toBeVisible()
      await expect(page.getByRole('main')).toBeFocused()
    } finally {
      releaseWindows()
    }
  })
}

test('keeps the opening links visible when the period lookup is empty or fails', async ({ browser }) => {
  for (const [response, label] of [
    [{ json: { windows: [] } }, 'Log In'],
    [{ status: 503, json: { detail: 'Fixture period request failed' } }, 'Time Machine saves'],
  ]) {
    const page = await browser.newPage({ viewport: { width: 320, height: 280 } })
    const releaseWindows = await delayOpeningWindows(page, response)
    try {
      await page.goto('/time-machine')
      const link = page.getByRole('link', { name: label, exact: true })
      await link.focus()
      await expect(link).toBeInViewport({ ratio: 1 })
      releaseWindows()
      if (response.status) {
        await expect(page.getByRole('button', { name: 'Try again' })).toBeVisible({ timeout: 12_000 })
      } else {
        await expect(page.getByRole('heading', { name: 'No playable periods yet' })).toBeVisible()
      }
      await expect(page.locator('.game-loading')).toHaveCount(0)
      await expect(link).toBeFocused()
      await expect(link).toBeInViewport({ ratio: 1 })
    } finally {
      releaseWindows()
      await page.close()
    }
  }
})

test('reflows enlarged records and renders the self-hosted font', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 720 })
  await installHistoricalFixture(page)
  await page.goto('/time-machine/records')
  await page.addStyleTag({ content: 'html{font-size:200% !important}' })
  await expect(page.getByText('1,403')).toBeVisible()
  await page.evaluate(() => document.fonts.ready)
  expect(await page.evaluate(() => ({
    overflow: document.documentElement.scrollWidth > innerWidth,
    font: document.fonts.check('16px Pretendard'),
    first: getComputedStyle(document.querySelector('.time-machine')).fontFamily.split(',')[0],
  }))).toEqual({ overflow: false, font: true, first: 'Pretendard' })
  const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze()
  expect(scan.violations).toEqual([])
})

test('a changed clock does not enable an order with a previous close', async ({ page }) => {
  await installHistoricalFixture(page)
  await page.goto('/time-machine/games/23/order/000001')
  const confirm = page.getByRole('button', { name: 'Confirm buy' })
  await expect(confirm).toBeEnabled()
  await page.getByRole('button', { name: 'Next day' }).click()
  await expect(page.locator('.tm-clockbar strong')).toHaveText('Nov 4, 1997')
  await expect(confirm).toBeDisabled()
})

test('two tabs share the first guest credential', async ({ page, context }) => {
  const another = await context.newPage()
  let guestCreations = 0
  const options = { guest: false, onGuest: () => { guestCreations += 1 } }
  await Promise.all([installHistoricalFixture(page, options), installHistoricalFixture(another, options)])
  await Promise.all([
    page.goto('/time-machine/new?random=1'),
    another.goto('/time-machine/new?random=1'),
  ])
  await Promise.all([page, another].map(tab => tab.getByRole('button', { name: 'Start the game' }).click()))
  await Promise.all([page, another].map(tab => expect(tab).toHaveURL(/\/time-machine\/games\/23$/)))
  expect(guestCreations).toBe(1)
  await another.close()
})

test('historical setup bounds currency and duration and keeps the cash presets', async ({ page }) => {
  await installHistoricalFixture(page)
  await page.goto('/games/new')
  await expect(page).toHaveURL(/\/time-machine\/new$/)
  const cash = page.getByLabel('Starting cash')
  for (const value of ['-1', '1.5', '999999', '1000000001']) {
    await cash.fill(value)
    expect(await cash.evaluate(input => input.validity.valid)).toBe(false)
  }
  await page.getByRole('button', { name: '₩1,000,000', exact: true }).click()
  await expect(cash).toHaveValue('1000000')
  expect(await cash.evaluate(input => input.validity.valid)).toBe(true)
  await page.getByText('Advanced options').click()
  const duration = page.getByLabel('Run length in days')
  for (const value of ['-1', '2.5', '3651']) {
    await duration.fill(value)
    expect(await duration.evaluate(input => input.validity.valid)).toBe(false)
  }
})

test('mobile God Mode needs confirmation and exposes cash and date tools', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const commands = await installHistoricalFixture(page)
  const resumeCashSave = Promise.withResolvers()
  await page.route('**/historical-games/23/commands', async route => {
    if (route.request().method() === 'POST' && route.request().postDataJSON().kind === 'god-cash') {
      await resumeCashSave.promise
    }
    await route.fallback()
  })
  await page.goto('/time-machine/games/23')
  await page.getByRole('link', { name: 'God Mode', exact: true }).click()
  await page.getByRole('button', { name: 'Enable God Mode' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Enable God Mode' }).click()
  const cash = page.getByRole('spinbutton', { name: 'Fund cash (KRW)' })
  const date = page.getByLabel('Destination date')
  await cash.fill('25000000')
  await page.getByRole('button', { name: 'Apply cash' }).click()
  try {
    await expect(cash).toBeDisabled()
    await expect(date).toBeDisabled()
  } finally {
    resumeCashSave.resolve()
  }
  await expect(cash).toHaveValue('25000000')
  await date.fill('1997-11-11')
  await page.getByRole('button', { name: 'Jump', exact: true }).click()
  await expect(page.locator('.tm-clockbar strong')).toHaveText('Nov 11, 1997')
  expect(commands.map(command => command.body.kind)).toEqual(['god', 'god-cash', 'god-jump'])
})
