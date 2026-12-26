---
name: verify
description: Check a Stock Game change in the real running app. Use before committing a change to a page, component, style, text, API route, trading rule or game logic. Skip it for changes only to docs, tests, workflows or data ingestion.
---

`scripts/check.sh` shows that the tests pass, but its browser tests use a pretend API. This runs the real API and the real frontend together, in development mode; the full gate makes the production build. It takes a few minutes.

## 1. Start the app

Install both halves first if `backend/venv` or `frontend/node_modules` is missing (Commands in [AGENTS.md](../../../AGENTS.md)). Then run this in the background and keep it running until step 4. It prints `Ready` after about six seconds.

```sh
.claude/skills/verify/start.sh
```

It creates a new SQLite database in `frontend/test-results/`, runs the history migrations on that file and adds one made-up 1997 period to play. It never opens `backend/stock_game.db` or reads `backend/.env`, and it stops at once if something already uses port 8000 or 5173. Leave that server alone and report that this check could not run. Running a migration on any other database still needs a backup and the owner's approval.

## 2. Use the change like a player

Save this as `frontend/test-results/verify/look.mjs`, add the clicks and typing that reach your change, and run `node frontend/test-results/verify/look.mjs`. If `~/.agents/bin/heavy` exists, put `~/.agents/bin/heavy browser --` in front.

```js
import { chromium } from '@playwright/test'

const base = 'http://localhost:5173'
const browser = await chromium.launch()
const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
page.setDefaultTimeout(8000)
page.on('pageerror', (e) => console.log('page error:', e.message))
page.on('response', (r) => { if (r.status() >= 400) console.log(r.status(), r.request().method(), r.url()) })

// The app opens in Korean. The steps below use the English labels.
await page.goto(`${base}/time-machine`)
await page.evaluate(() => localStorage.setItem('lang', 'en'))
await page.reload()
await page.getByRole('button', { name: 'Close guide' }).click()
await page.getByRole('link', { name: 'Start on this date' }).click()
await page.getByRole('button', { name: 'Start the game' }).click()
await page.waitForURL('**/games/*')
const game = page.url()

await page.goto(`${game}/order/000001?venue=KRX`)
await page.getByLabel('Number of shares').fill('2')
await page.getByRole('button', { name: 'Confirm buy' }).click()
await page.getByText('2 shares', { exact: true }).waitFor()
for (const [width, lang, theme] of [[390, 'ko', 'light'], [1280, 'en', 'dark']]) {
  await page.setViewportSize({ width, height: 900 })
  await page.evaluate(([l, t]) => { localStorage.setItem('lang', l); localStorage.setItem('stockGameTheme', t) }, [lang, theme])
  await page.reload({ waitUntil: 'networkidle' })
  // Use the changed part here. Every round reloads, so an open dialog or typed text starts over.
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  console.log(width, lang, theme, 'sideways overflow', overflow)
  await page.screenshot({ path: `frontend/test-results/verify/${width}.png`, fullPage: true })
}
await browser.close()
```

Look at every screenshot, then go through the parts of [Responsive and accessibility checks](../../../docs/UI_DESIGN.md#responsive-and-accessibility-checks) that your change touches. For account screens, register a made-up player at `/register`; it exists only in the throwaway database. Live prices come from Yahoo, so without a network those screens show their unavailable state.

## 3. Try to break it

Pick what fits the change:

- The order is for 0, -3, 1.5 or 999999999999 shares, or for more than the cash allows.
- The player double-clicks Confirm. Only one order may go through.
- A second tab still shows the old day after the first tab moves on. Its order must be refused.
- The player reloads or goes Back halfway through an order.
- The screen is 320 px wide with text at 200%: `page.addStyleTag({ content: 'html{font-size:200% !important}' })`.
- The API is down. Use `page.route('http://127.0.0.1:8000/**', (route) => route.abort())`.

After each one, check that cash, holdings and filled orders still add up.

## 4. Stop the app and report

Stop only the script you started; both servers stop with it. Do this before the browser tests in `scripts/check.sh`, because they empty `frontend/test-results/`. Say what you played, what you tried and what you saw, including anything you could not check. If it did not start, give the error.
