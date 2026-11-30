# Regression Smoke

Run this from the repository root before commit/push:

```bash
./scripts/regression-smoke.sh
```

The command uses the existing backend pytest setup with an in-memory database and mocked market data, then runs a rendered Chromium navigation check for both Market and Watchlist. It does not need production credentials, Supabase access, or live market prices.

This is a fast subset, not the whole suite. `venv/bin/pytest` runs 278 backend tests, including the security regressions (rate limiting, CORS, docs gating, ticker and quantity validation, dependency pinning) that this smoke deliberately skips. Run both before pushing.

The frontend also has 37 unit/config tests and 7 rendered Chromium flows. Run `npm test` and `npm run test:e2e` separately; they are intentionally not part of this fast smoke command. The rendered flows cover the complete trade/review journey, secondary workspace navigation, a 390px viewport plus a 375px overflow check, dark/light themes, reduced motion, and dialog keyboard focus containment.

## Covered

- Auth register/login through FastAPI routes
- Create throwaway game sessions and list them
- Search stock detail and popular-stock detail API paths
- Watchlist add/remove and global user-level persistence across games
- KRW/USD exchange, buy, sell, account, holdings, transactions, and analytics routes
- Session data isolation between two active games
- Cross-user session access returns 404
- Archived and expired games block trading/exchange
- Delete removes only the selected session's scoped holdings, transactions, and snapshots
- Watchlist and another owned session survive session delete
- Watchlist/Market source code still routes stock clicks to `/games/:sessionId/search?ticker=...`

## Known Limitations

- This is not a browser E2E test. It does not click the real DOM, verify rendered charts, or exercise Vercel/Render/Supabase integration.
- Prices, FX, the market discovery list, and stock search are mocked in the backend smoke for repeatability.
- The frontend navigation check is source-level. If the implementation is rewritten while preserving behavior, update the check with the new stable pattern.

## Production demo permissions

Use the [demo maintenance runbook](docs/DEMO_MAINTENANCE.md) to verify public and editor access without modifying production demo data.

## Manual QA Checklist

- Log in with a non-production test account.
- Create a throwaway game, confirm it appears in My Games, and open it.
- Add a stock to the watchlist from Search, open it from Watchlist, and confirm the URL is `/games/:sessionId/search?ticker=...`.
- Open a popular Market stock and confirm the same full stock detail route.
- Search a stock directly and confirm detail, chart state, and trade controls load.
- Exchange KRW/USD, buy, sell, then confirm Portfolio, Transactions, and Analytics update.
- Create a second game and confirm holdings/transactions from the first game do not appear there.
- Confirm the watchlist remains visible across both games.
- Archive the throwaway game and confirm trading/exchange are blocked.
- Delete the throwaway game and confirm other games and watchlist items remain.


For all gates use `./scripts/verify.sh`; CI invokes its backend and frontend modes.
The stock navigation check now clicks both lists and verifies the selected session
and ticker in the destination URL, then waits for the trade ticket. The former
regex source checker was deleted because matching source text did not establish
that routing worked. Install Chromium before running this smoke subset.
