# Stock Game
Paper-trading game: FastAPI backend (`backend/`) + Vite/React frontend (`frontend/`), Postgres/SQLite. Full rule text: docs/agent-notes.md.
Scope is set by `MAINTENANCE.md`; features, schema, session-ownership or trading-rule changes need a separately approved phase.
Evidence order: source/tests, Git, docs/DECISIONS.md, docs/ROADMAP.md, PROJECT_STATUS.md, then `.memory/` for context only.
Explain in Korean with English technical terms. Auth, DB, ownership, session data, trading, exchange, delete/archive and migrations are high-risk: surface the risk before changing them.

Execution: CLOUD-OK
UI checks in the cloud: headless Playwright against a dev server inside the VM, or the PR preview URL; never the owner's Chrome.

## Layout
- `backend/app/` routes, services, schemas; `backend/tests/`; `backend/Procfile`, `render.yaml`
- `frontend/src/`, `frontend/vercel.json` (CSP); `supabase/` SQL
- `scripts/` check.sh, verify.sh, regression-smoke.sh; `docs/` DECISIONS, ROADMAP, UI_DESIGN, agents/

## Commands
Python 3.11, Node 22.13+ (Node 24 in CI and Vercel).
- Backend (in `backend/`): `python3.11 -m venv venv`, `venv/bin/pip install -r requirements.txt -r requirements-dev.txt`, `venv/bin/uvicorn app.main:app --reload`
- Backend tests: `env -u JWT_SECRET_KEY DATABASE_URL=sqlite:///:memory: venv/bin/pytest`; `venv/bin/python -m compileall app tests`
- Setup: copy `.env.example` to `.env` only if absent; set `JWT_SECRET_KEY` before starting the API.
- Frontend (in `frontend/`): `npm ci --no-audit`, `npm run dev`, `npm test`, `npm run lint`, `npm run build`, `VITE_API_URL=http://127.0.0.1:8000 npm run test:e2e` (needs Chromium)
- Root: `./scripts/regression-smoke.sh`, `git diff --check`

## Verify
`scripts/check.sh [--fast] [--part backend|frontend]` (wraps `scripts/verify.sh`; same as CI); ends with `GATE: PASS`. Paste the last lines.
`--fast`: unit tests and lint only (no build, e2e, PostgreSQL). Full backend needs `AUDIT_POSTGRES_URL` (disposable DB `stock_game_audit` on 127.0.0.1). Run backend checks only if backend changed.
Browser/e2e checks: headless Playwright via `~/.agents/bin/heavy browser -- <cmd>`.
`main` requires a PR with green `backend`/`frontend` checks.
Before you commit a change to what the app does or shows, follow `.claude/skills/verify/SKILL.md`: play it on a throwaway database and try to break it.

## Gotchas
- Memory: read `.memory/README.md` at session start; update `.memory/handoff.md` before ending. Decisions go in docs/DECISIONS.md.
- `GameSession` owns cash and session holdings; null `game_session_id` = Legacy Portfolio; watchlist is user-level. Keep compatibility adapters and balance mirror.
- Session access via `get_owned_session()` (404 across users); delete removes only that session's scoped rows. Use the canonical lifecycle resolver; ended sessions reject trading, archive is manual.
- Ended results keep saved valuations and per-currency realized P/L; show unavailable/error, never invented zeros.
- Portfolio hooks need explicit Session/Legacy scope (API paths, query identity, invalidation).
- Migrations are manual historical scripts: rerun only for verified drift, with backup and approval. `create_all()` does not upgrade SQLite.
- For demo maintenance and production QA rules, see docs/agent-notes.md under Project boundaries.
- Keep Procfile and render.yaml aligned (one worker, `MALLOC_ARENA_MAX=2`). Deploy builds need `VITE_API_URL`, allowed in `vercel.json` CSP; CORS uses the sole `FRONTEND_URL`.
- Security hardening (auth timing, rate limits, TICKER_PATTERN, CORS, /docs gating, pinned deps) must not be loosened without explicit request; see "Hardening in place" in docs/agent-notes.md.
- Accepted-not-planned items (JWT revocation, RLS, money as floats, etc.): raise them, don't fix silently (docs/DECISIONS.md, 2026-11-14).
- Read `docs/THREAT_MODEL.md` before you change sign-in, game ownership, trading, stored data, a public route or a deployment setting.

## Docs
docs/agent-notes.md (full rules and hardening list), docs/agents/ (issue tracker, triage labels `needs-triage`/`needs-info`/`ready-for-agent`/`ready-for-human`/`wontfix`, domain), `CONTEXT.md` vocabulary. Issues: GitHub `mhju0/stock-game` via `gh`.
