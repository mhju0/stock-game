# <img src="frontend/public/favicon.svg" width="36" height="36" alt=""> Stock Time Machine

Stock Time Machine is a paper-trading game for past markets. In a playable
period, choose a date or random run, trade with virtual money, and compare the
finished fund with the S&P 500 over the same period.

**[Open Stock Time Machine](https://stock-game-gray.vercel.app/time-machine)**

No historical periods are open at launch. You can browse saved portfolios and
results in the [read-only demo](#browse-the-read-only-legacy-demo). The start
screen lists periods as their data rights and coverage are verified. Guests
can resume their historical runs in the same browser and move them to an
account later. Existing accounts can still open saved live games from Games.

<img src="docs/screenshots/stock-time-machine.png" width="900" alt="The live Stock Time Machine entry screen">

[Mobile entry screen](docs/screenshots/stock-time-machine-mobile.png)

## Browse the read-only legacy demo

Sign in with username `demo` and password `demo1234`. The shared account is read-only. Browse three active strategies (US Tech Momentum, Global Balanced Core and Korea Dividend Value) and three past games. The legacy demo shows saved portfolios and results. The first sign-in can take longer while the free server wakes up. [Open the demo sign-in](https://stock-game-gray.vercel.app/login)

<img src="docs/screenshots/demo-games.png" width="900" alt="The public demo showing three active strategies and three past games">

The Market tab shows the 100 largest companies by market cap in each supported US and Korean market. The list refreshes on demand and displays the quote date. If a refresh is slow or the provider is unavailable, the page can show a dated, read-only reference snapshot.

<img src="docs/screenshots/market-cap-ranking.png" width="900" alt="The US market cap ranking from the Dec 2, 2026 close, showing company names, market caps and prices">

[Demo sign-in screenshot](docs/screenshots/auth-showcase.png) · [Benchmark comparison with test data](docs/screenshots/performance-benchmark.png)

## Engineering decisions

- A historical game pins a dataset version, stores its simulated date and keeps orders, positions, and results on the server. Market reads are bounded by that date.
- Historical results use the same-period S&P 500 price index, with verified FX where a common currency is available. Blind runs conceal stock labels and dates until the result.
- Each game owns cash, holdings, transactions and valuation snapshots. Shared ownership checks hide other users’ sessions with a 404; watchlists remain user-level.
- Trading resolves session lifecycle before mutation. Ended games retain saved results and reject new trades; client portfolio scopes separate session and legacy query paths.
- Keyed buy, sell and exchange requests can replay an existing order without duplicating it. The browser keeps the key for an open ticket; closing it and submitting again creates a new order.

React · Vite · TanStack Query · FastAPI · SQLAlchemy · PostgreSQL (production) / SQLite (local) · Vercel + Render

## Run locally

Use Python 3.11 and Node 22.13+ (Node 24 in CI and Vercel). Start the backend and frontend in separate terminals.

```bash
cd backend
python3.11 -m venv venv
venv/bin/pip install -r requirements.txt -r requirements-dev.txt
test -e .env || cp .env.example .env
# Set JWT_SECRET_KEY in .env before starting.
venv/bin/uvicorn app.main:app --reload
```

```bash
cd frontend
npm ci --no-audit
npm run dev
```

Local development defaults to SQLite and the API at `http://127.0.0.1:8000`. See [backend configuration](backend/.env.example). Production builds require `VITE_API_URL`, `DATABASE_URL` and the matching `FRONTEND_URL`; interactive API docs and developer fund controls stay disabled by default.

For historical development, export `DATABASE_URL` for a disposable database
in the shell that starts the backend. After the app tables exist, pass that
same URL as `--database-url "$DATABASE_URL"` to migrations 005 through 008 and
the ingest, verify, and promote commands. The synthetic fixture exercises
promotion without network access. [Migration and ingest commands](backend/scripts/migrations/README.md)

## Scope and checks

The legacy market screen can show stale or unavailable quotes. Its Yahoo provider
is unofficial. Historical gameplay uses the promoted data attached to each run.
All trades and balances are simulated.

[Verification script](scripts/check.sh) · [Regression smoke and QA limits](REGRESSION_SMOKE.md) · [Verified project record](PROJECT_STATUS.md) · [Maintenance policy](MAINTENANCE.md) · [Decisions](docs/DECISIONS.md)

## License

Copyright (c) 2026 Michael Ju. All rights reserved.
No license is granted for use, copying, modification, or distribution of this code as of 2026-07-30. This repository is public for portfolio review purposes only.
