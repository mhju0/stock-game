# Threat model

Read this before you change sign-in, game ownership, trading, stored data, a public route or a deployment setting. It says what Stock Game exposes, what protects it today and which limits are accepted, so that each change gets the right amount of care. If it disagrees with the code or [DECISIONS.md](DECISIONS.md), they win.

Checked against the code on 2026-12-26 at c5c7ca0.

## What is exposed

- Vercel serves the React app. The API runs on Render and uses Postgres on Supabase.
- Without signing in, a caller can reach `/`, `/health/db`, registration and login, the stock, exchange-rate and `/market/*` routes, `/game/benchmark/{index}`, `/historical-games/windows` and `/historical-games/guest`.
- Portfolio, trading, game, watchlist, analytics and account routes need a bearer token. Saved Time Machine games and `/history/*` accept a token or a guest credential.
- The browser keeps the access token and any guest credential in `localStorage`.
- The repository is public.

Accounts hold a username, a password hash and simulated money. They hold no other personal data.

## What matters most

1. `JWT_SECRET_KEY`, which signs every access token, and the database connection, which owns the tables.
2. Each player's games, holdings and trades staying their own.
3. Honest results. A finished game's saved result must not change or show an invented value.
4. The shared demo. Visitors can only read it.
5. The live demo staying up on free hosting with one API worker.

## What can go wrong, and what stops it

| What could happen | What stops it today | Where |
| --- | --- | --- |
| One player reads or changes another's game | Every session lookup filters by owner and answers 404. Guest credentials are stored only as digests | `backend/app/services/game_session_service.py`, `backend/app/services/historical_session_service.py` |
| A visitor changes the shared demo | Demo tokens cannot write unless they come from the owner's maintenance sign-in | `backend/app/auth.py` |
| A stranger guesses passwords, or uses up an account's attempts to lock its owner out | Login limits per address and per process run before hashing, and the per-account budget is charged only after a failure | `backend/app/routes/auth.py`, `backend/app/services/auth_rate_limit.py` |
| Login timing reveals usernames, or someone registers a look-alike of the demo name | An unknown name still costs one hash check. A name that differs from the demo name only in letter case, outer spaces or full-width letters is refused | `backend/app/routes/auth.py` |
| A script uses up the Yahoo quota or floods trades | Market data is limited per address and trades per account. Price caches are bounded and remember misses | `backend/app/services/public_rate_limit.py`, `backend/app/services/market_data_provider.py` |
| Hostile input reaches a Yahoo address, the money math or an error body | Tickers and quantities are bounded, money fields reject NaN and infinity, bodies stop at 64 KiB, and 422 answers drop the `input` field | `backend/app/schemas.py`, `backend/app/main.py` |
| A resent order runs twice | A request with the same `Idempotency-Key` returns the stored result, though live trades do not require the key. A Time Machine order from an outdated screen gets a 409 | `backend/app/routes/trading.py`, `backend/app/routes/historical_games.py` |
| An ended game is traded, reopened or given a made-up result | Ended games reject trading and reactivation, and missing values show as unavailable | `backend/app/services/game_session_service.py`, `backend/app/services/session_report_service.py` |
| Supabase API roles read or empty the tables | Row-level security is on with no policies, and those roles' table grants are revoked | `supabase/migrations/20260708000000_enable_rls_on_app_tables.sql`, `backend/scripts/migrations/004_revoke_api_role_grants.py` |
| Another site calls the API, or an injected script sends the token away | The API allows one origin without credentials, and the frontend CSP limits scripts and connections | `backend/app/main.py`, `frontend/vercel.json` |
| API docs or fund controls appear in production | Both need `ENABLE_DEV_TOOLS`, and a production frontend build fails if its dev-tools flag is on | `backend/app/main.py`, `backend/app/routes/admin.py`, `frontend/src/buildGuard.js` |
| A changed package or moved action tag enters a build | Python packages and workflow actions are pinned, and workflow tokens have least privilege | `backend/constraints.txt`, `.github/workflows/ci.yml` |

## Already decided

Do not report these as new findings or fix them in passing. Raise one if your change depends on it. The first five are in [DECISIONS.md](DECISIONS.md), 2026-11-14, with the reasons.

- There is no token revocation, logout endpoint or password change.
- Registration says when a username is taken.
- There are no row-level security policies, and `FORCE ROW LEVEL SECURITY` is not set.
- There is no separate least-privilege database role.
- Live-game money is stored as binary floats. Time Machine money is decimal.
- Rate limits live in memory and reset on restart ([ROADMAP.md](ROADMAP.md)).
- The status and summary routes value an ended live game at current prices. Its result page uses the saved values ([ROADMAP.md](ROADMAP.md)).
- With `ENABLE_DEV_TOOLS` on, any signed-in user of that development environment may change funds ([DECISIONS.md](DECISIONS.md), 2026-12-16).

## How much care a change needs

Ordinary care is enough for the theme and language switches, which only save a display preference, and for the synthetic history in `backend/tests/fixtures/history/`.

Ask the owner first about:

- new features, the schema, session ownership or trading rules ([MAINTENANCE.md](../MAINTENANCE.md));
- loosening anything under "Hardening in place" in [agent-notes.md](agent-notes.md);
- running a migration or a backfill against production, or promoting a historical period there ([migrations README](../backend/scripts/migrations/README.md));
- production demo access ([DEMO_MAINTENANCE.md](DEMO_MAINTENANCE.md)).

For any other change to sign-in, stored data, trading, deletion or archiving, say what the risk is before you make it ([AGENTS.md](../AGENTS.md)).
