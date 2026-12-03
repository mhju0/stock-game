# Stock Game

Paper trading for Korean and US stocks, with separate investment challenges and benchmark comparisons.

**[Live app](https://stock-game-gray.vercel.app)**

Choose a starting balance and duration, trade virtual KRW/USD funds, and compare results with the KOSPI and S&P 500. Prices come from Yahoo through yfinance; orders and money are simulated, with no brokerage execution.

## Try the public demo

Sign in with username `demo` and password `demo1234`. The shared account is read-only. Browse three active strategies (US Tech Momentum, Global Balanced Core and Korea Dividend Value) and three past games. Create your own account to start a game or place simulated trades. The first sign-in can take longer while the free server wakes up. [Open the demo sign-in](https://stock-game-gray.vercel.app/login)

<img src="docs/screenshots/demo-games.png" width="900" alt="The public demo showing three active strategies and three past games">

The Market tab shows the 100 largest companies by market cap in each supported US and Korean market. The list refreshes on demand and displays the quote date. If a refresh is slow or the provider is unavailable, the page can show a dated, read-only reference snapshot.

<img src="docs/screenshots/market-cap-ranking.png" width="900" alt="The US market cap ranking from the Dec 2, 2026 close, showing company names, market caps and prices">

[Demo sign-in screenshot](docs/screenshots/auth-showcase.png) · [Benchmark comparison with test data](docs/screenshots/performance-benchmark.png)

## Engineering decisions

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

## Scope and checks

Quotes can be unavailable or stale; yfinance is unofficial.

[Verification script](scripts/check.sh) · [Regression smoke and QA limits](REGRESSION_SMOKE.md) · [Verified project record](PROJECT_STATUS.md) · [Maintenance policy](MAINTENANCE.md) · [Decisions](docs/DECISIONS.md)

## License

Copyright (c) 2026 Michael Ju. All rights reserved.
No license is granted for use, copying, modification, or distribution of this code as of 2026-07-30. This repository is public for portfolio review purposes only.
