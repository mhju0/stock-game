# Stock Time Machine UI

The Round 7 t-desk7 prototype sets the visual direction. Use 주식 타임머신 / Stock Time Machine for the historical game.

## Navigation

Welcome offers a date, a random start, and named eras supported by promoted data. List eras from newest to oldest. When no periods qualify, introduce the game, explain when periods open, and make access to saved account games the primary action. Keep Time Machine saves available from the opening navigation. Setup keeps fund name, market, starting cash and the start decision visible. Duration and God Mode belong under Advanced options. The first-visit guide opens in English and offers 한국어로 보기. Closing it returns keyboard focus to the launch control, or to the main region after an automatic opening.

On desktop, use the Ink sidebar to move between the dashboard, market, portfolio, records, games, daily challenge and settings. On phones use a bottom tab bar and keep the current date and clock actions near the top of the run. Use **Games** for the English tab. Existing live sessions remain accessible from the account games link and their established URLs. Historical setup offers historical play only.

## Opening and sign-in

Use the same Stock Time Machine wordmark, Pretendard and Ink colors on Welcome, Sign In and Register. Align the brand and page content to one gutter. Keep theme and language together in the header and let the controls wrap into a second row when needed. The brand returns to Welcome.

On desktop, the introduction and task card share a top edge. Stack them in reading order on narrow screens. In the playable state, align the date and random cards' titles, date readouts, inner padding and action baselines. Give the date choice the filled button. In sign-in, use persistent labels, align the fields with the filled submit button, and place the read-only demo credentials below the form. Keep loading, slow-server and error feedback beside the form. Preserve focus as periods load. Let the first keyboard focus reach the navigation on direct load and focus the main region on in-app navigation or return.

## Typography and color

Self-host Pretendard Variable under the SIL Open Font License. Put Pretendard first across the opening, historical screens and saved account games. The app loads it from its own origin under the existing font-src rule. Use tabular numerals for money, dates and comparative figures. Use the same font family and sizing relationships in both languages. Let Korean and English labels wrap at 200% text size.

Use the monochrome Reverse Index mark from `frontend/public/favicon.svg` for the browser tab, wordmark and README. Keep its two rewind triangles separate. Use neutral gray surfaces, white panels in light mode and lighter graphite panels in dark mode. Reserve color for data and status. Keep controls and focus rings legible in both. In Korean, gains are red and losses blue. In English, gains are green and losses red. Preserve the sign and the label in both languages. Use neutral ink for the S&P 500 and separate semantic colors for order side. Ended historical results follow the current theme with an ink top rule. Use weight and position to distinguish years.

## Historical workspaces

- Play leads with the number of trading days, the fund return, and S&P 500 return over the same period. Label the compact percentage-point difference **vs S&P**. Use the initial cash and value history for the chart and label unavailable data with an em dash. Show active star pace under the chart.
- Market lists the universe as of the run's date. Show the known listing date in Stock detail. Stock details use a valid description list. Blind Mode uses aliases and relative dates until completion.
- Order keeps the shares and estimated total visible. Put the confirmation action after those fields. Portfolio contains the current value, cash, holdings and fills.
- Movers use one full-width column when only one direction has values. Ended screens distinguish the USD reference and the fund currency. Show annualised figures inside Details when applicable.
- Records shows saved runs and eligible stars. KPI values and labels wrap and reflow as text grows, and an era's year appears once. Daily leads to its server-selected start. Settings hosts language, theme, sign-in and the explicit guest transfer.

## Saved account games

Use the Stock Time Machine wordmark and language and theme controls in the saved-game workspace. The wordmark leads to Welcome. My Games stays available in the navigation, and the selected game's existing routes provide trading, portfolio, analysis and records.

Align the saved-game heading, cards and actions to the same gutter. Give active games a filled Continue button and ended games an outlined View button. Let player-entered titles wrap. Give the saved value its own row in narrow cards. Use two columns for the other metrics while the labels fit and one column at larger text sizes. Let the mobile header scroll with the page so the wrapped controls stay clear of keyboard focus. On very short viewports, put the bottom navigation and its More menu in the page flow so every menu item can scroll into view. Keep portfolio and benchmark strokes neutral. Use dedicated status colors for errors and confirmations in both languages.

## Responsive and accessibility checks

Keep headings, rows and card edges aligned. Preserve space for grouped amounts and units. Use scroll-padding with sticky controls and return bars to normal flow in short viewports. Prefer wrapping and reflow to truncating labels or values. Test at 320 px, 390 px and desktop with Korean and English, both themes, 200% text and the effective layout at 200% desktop zoom. Run axe on every screen and exercise keyboard focus, error states, and the end-to-end trade and result flow.

The source for spacing and composition is t-desk7. The 2026-12-09 audit supplies the font, focus, reflow, wording, markup, order tokens and layout acceptance criteria.

## Monochrome review

Check each change against the following criteria before release.

- **Hierarchy.** Identify the title, key figure and primary action with color removed. Use the same surface roles across themes, following [Carbon's color guidance](https://carbondesignsystem.com/elements/color/overview/).
- **Meaning.** Each hue should distinguish data, an order side or a status. Pair it with a label, sign or other visible cue. Compare gains, losses and errors in both languages.
- **Contrast.** Check normal text at 4.5:1 and large text at 3:1 against its actual surface using [WCAG contrast guidance](https://www.w3.org/WAI/WCAG21/Understanding/contrast-minimum.html). Check focus rings and meaningful control edges at 3:1.
- **Identity.** Compare the tab at 16 px with the navigation at 18 and 28 px. Check the gap between triangles and the outer edge against dark chrome.
- **Layout.** Run the screen matrix above. Inspect actual screenshots for alignment, wrapping, padding and chart labels even when automated checks pass.
