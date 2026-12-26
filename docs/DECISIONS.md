# Decision Ledger — stock-game

A chronological record of decisions that shaped this project, including the ones
that were later undone. Code and git show *what* was built; this file exists for
the *why*, and especially for the things that were built and then removed, where
the code no longer carries the answer.

**Statuses**

| Status | Meaning |
|---|---|
| `ACTIVE` | In force today. |
| `REVERSED` | Implemented, then deliberately undone; the earlier state was restored. |
| `SUPERSEDED` | Replaced by a later decision; the direction changed rather than reverted. |
| `DEFERRED` | Agreed to be worth doing, consciously postponed, gated on something. |
| `EXPERIMENTAL` | Tried, kept, but not settled. |
| `ABANDONED` | Planned or started, dropped without replacement. |
| `UNKNOWN` | Evidence of a decision exists but its content or outcome could not be recovered. |

**Evidence tags:** `[Verified]` read from repo/git/GitHub during this audit ·
`[Inferred]` reasoned from verified material · `[Unknown]` not checkable ·
`[Conversation]` sourced only from prior assistant-session history.

---

## 2026-03 — Origin

### D-01 · Multi-profile account model ("God Mode") — `SUPERSEDED`

**Decided:** Ship a profile-selection screen. One deployment, several named
profiles, all routes filtered by `user_id`, cascading deletes for profile
management, and a "God Mode" that could rewrite historical snapshots.

**Previous:** A single implicit user.

**Why:** `[Inferred]` Fastest way to demo multiple portfolios side by side without
building authentication.

**What changed:** Within a day, `7e19d25` (2026-03-25) restructured to *one user
with multiple strategy games plus a game hub*. Profile selection survived four
more months as dead weight until `cb41b51` (2026-07-08) deleted
`frontend/src/pages/ProfileSelect.jsx` when real JWT auth landed.

**Why it changed:** `[Inferred]` "Several profiles" and "one person running
several strategies" are the same UI but different products; the second is the one
with a real user story, and it is the one that survived into `CONTEXT.md`.

**Current state:** Gone. `UserContext` survives but now holds a JWT-derived user id.

**Evidence:** `22f2037`, `7e19d25`, `cb41b51`.

---

### D-02 · Bilingual stock names — `REVERSED`

**Decided:** Show every stock's name in both Korean and English.

**What changed:** Reverted the same day by `5697976` (2026-03-24), titled
"Revert bilingual stock names — keep native names for all stocks".

**Why it changed:** `[Inferred]` The full-i18n commit two days later
(`425efa7`) covers UI chrome; stock *names* are proper nouns. Rendering
"삼성전자 / Samsung Electronics" everywhere costs layout and reads worse than the
native name. `336122a` later spends a whole commit on ko/en layout height parity,
which is the same pressure showing up again.

**Current state:** Native names only. `frontend/src/utils/stockNames.js` and
`backend/app/services/stock_service.py` keep separate `KR_STOCK_NAMES_EN` /
`US_STOCK_NAMES_EN` maps for display where an English label is genuinely needed.

**Evidence:** `a121805` (added), `5697976` (reverted).

---

### D-03 · One user, multiple Game Sessions, with a game hub — `ACTIVE`

**Decided:** The product unit is a *Game Session* — a user-owned, time-bounded
trading run with its own cash, holdings, transactions, snapshots, and lifecycle.
A user may run several concurrently and browse them from a hub.

**Why:** `[Inferred]` It is the only framing under which "compare my return to the
S&P 500 over this window" means anything, and it is what makes replay possible.

**Current state:** The entire architecture. Codified in `CONTEXT.md`, enforced by
`game_sessions` owning playable state, and by every session-scoped route.

**Evidence:** `7e19d25`; `CONTEXT.md`.

---

### D-04 · React Query for client server-state — `ACTIVE` (still partial)

**Decided:** Move fetching, caching, and invalidation into React Query rather than
hand-rolled effects.

**Why:** `[Verified]` Three consecutive commits on 2026-03-25 (`29c04ac`, `5305d07`,
`7bce468`) rewrite Watchlist and TradeModal for the same reason: "removed
redundant API calls", "improved watchlist update handling", "optimized data
retrieval".

**What changed:** A *full* migration was explicitly declined in 2026-07 (see D-24)
because the frontend had zero behavioral tests at the time. The query layer was
then deepened incrementally (issue #6, PR #34) once tests existed.

**Current state:** TanStack Query 5 owns session-data reads and mutations;
the callback-style `apiFetch`/`apiPost` helpers in `src/api.js` still serve unmigrated screens
(`apiGet` and `apiDelete` had no remaining callers and were removed in the 2026-12 audit).
Both are supported on purpose.

---

## 2026-07 — The build

### D-05 · Custom JWT auth, not Supabase Auth — `ACTIVE`

**Decided:** Hand-rolled HS256 JWT + bcrypt inside FastAPI. Token in
`localStorage`, user id decoded client-side.

**Previous:** No authentication (profile selection).

**Why:** `[Inferred]` The backend already owned all data access through
SQLAlchemy; adopting Supabase Auth would have meant either running policy-based
access *and* the FastAPI layer, or moving access control into Postgres entirely.
`FINAL_AUDIT.md` §7 names "custom JWT + RLS 선택의 실효" as one of three questions
a skeptical interviewer would press on — meaning it was a considered choice, not a
default.

**Consequences accepted:** no revocation, no logout endpoint, no password change,
7-day stateless tokens, and RLS that cannot actually enforce anything (D-06).

**Current state:** `backend/app/auth.py`. The server refuses to boot without
`JWT_SECRET_KEY` — no fallback secret anywhere.

**Evidence:** `2bc8f39`, `cb41b51`.

---

### D-06 · Enable RLS, write no policies — `ACTIVE` (deliberately incomplete)

**Decided:** Turn row-level security on for all six public tables, and stop there.

**Why:** `[Inferred]` Enabling RLS silences Supabase's linter and removes the
"anon can read everything through PostgREST" failure mode. Real per-table policies
are pointless while the app connects as the table owner, because owners bypass RLS
unless `FORCE ROW LEVEL SECURITY` is set. The actual access control is the FastAPI
ownership helper.

**Current state:** `supabase/migrations/20260708000000_enable_rls_on_app_tables.sql`
— six `ALTER TABLE … ENABLE ROW LEVEL SECURITY` statements, nothing else. Listed
in `PROJECT_STATUS.md` under "Deliberately open decisions". `[Unknown]` The live
database's role and policy state has never been queried.

---

### D-07 · Session scoping by additive nullable FK, migrated once, manually — `ACTIVE`

**Decided:** Add a **nullable** `game_session_id` to `holdings`, `transactions`,
and `portfolio_snapshots` rather than rewriting the schema. Backfill through a
standalone script that defaults to check-only, requires `--apply`, never makes the
column non-null, and never creates the final unique index.

**Previous:** All portfolio rows hung directly off `users`.

**Why:** `[Verified]` The script's own docstring: production usage "must be manual
and must happen only after taking a database backup", because the app uses
`Base.metadata.create_all()`, which creates missing tables but never alters
existing ones. Nullable + backfill means old rows keep working during and after
the change.

**Current state:** Applied once to production. `backend/scripts/migrations/README.md`
says explicitly: do not run this as part of normal development or deployment.
**Do not rerun migrations unless schema drift is found and approved.**

**Left undone on purpose:** phase 2 — `game_session_id NOT NULL` and the
`(game_session_id, market, ticker)` unique index. See D-32.

---

### D-08 · Lifecycle State is computed, never persisted — `ACTIVE`

**Decided:** One function resolves a Game Session's state, with fixed precedence:
terminal (`completed`/`archived`) wins → elapsed `end_date` means `expired` →
explicit non-terminal status → and only for rows with no status at all, the legacy
`is_active` boolean. Expiry is evaluated at read and trade time; no scheduler ever
writes a state transition.

**Why:** `[Verified]` Issue #1's implementation decisions state it directly: one
canonical precedence, no scheduler write, backend owns the semantics, the client
only translates for display. `[Inferred]` A persisted expiry would need a cron on
free-tier hosting that is not guaranteed to run — computing it cannot drift.

**Bonus property:** `[Verified]` because expiry is evaluated *before* an explicit
status is honored, an expired session stays expired even if its status is forced
back to `active`. That is what made the reopen hole (D-20) low severity rather
than a data-integrity failure.

**Current state:** `game_session_service.py:31-48`.

---

### D-09 · Cross-user access returns 404, not 403 — `ACTIVE`

**Decided:** One ownership helper filters on `user_id` and raises 404 for both
"missing" and "someone else's".

**Why:** `[Inferred]` A 403 confirms the resource exists. 404 leaks nothing.

**Current state:** `get_owned_session()`; every `{session_id}` route goes through
it; covered by regression tests and by the smoke suite.

---

### D-10 · Ended games are review-only; archiving is manual — `ACTIVE`

**Decided:** `expired`, `completed`, and `archived` sessions render as result
pages and reject trading and exchange server-side. Nothing auto-archives. Playing
again creates a *new* session; the old one is never reset or reused.

**Why:** `[Inferred]` A "final result" that can silently change is not a result.
This is also why game creation is non-destructive — the original 2026-03 behavior
of resetting on new-game was abandoned (`POST /game/new` now creates a separate
session and says so in a comment).

**Current state:** Enforced in `get_tradeable_session()`; the PATCH route rejects
`completed`/`archived` → `active` outright (D-20).

---

### D-11 · Ended-result invariants — `ACTIVE`

**Decided:** A finished game's result must not lie. Specifically: no live
market-price final valuation; realized P/L is not collapsed into a single KRW
number across currencies; best/worst stock is *omitted* when data is insufficient
or mixed currency makes comparison unfair; a result API failure shows an explicit
error and retry rather than a misleading `₩0`; unavailable return fields get no
positive/negative colour styling.

**Why:** `[Inferred]` Each of these is a specific way a portfolio screen can
present a confident wrong number. The `stock_result_unavailable_reason` field in
the result payload exists precisely to say *why* something was omitted.

**Current state:** `backend/app/services/session_report_service.py` `build_session_result`.

---

### D-12 · Cobalt on solid surfaces; retire "liquid glass" — `SUPERSEDED`

**Decided (2026-07-10/11):** Replace the translucent "liquid glass" treatment with
a solid-surface cobalt palette; brand mark instead of a gradient logo; chart
accents repointed to cobalt; the desktop top-nav **"More" dropdown dropped** in
favour of showing all links inline.

**Why:** `[Inferred]` Glass effects read as decoration on dense financial tables,
and a hidden "More" menu buries navigation on a product with ten destinations.

**What changed:** The whole visual system was replaced by v1.1's dark-first
"Midnight Market" (D-25). Note the nuance: the *desktop* More dropdown stayed
dead, but v1.1 reintroduced a **mobile-only** "more" sheet in the bottom tab bar
(`App.jsx:277`), which is a different pattern for a different constraint.

**Evidence:** `9a0b6d5`, `9a80092`, `a384f7b`, `8a14df8`, `dcb1305`; superseded by PR #30.

---

### D-13 · Agent instruction files and audit reports stay out of git — `ACTIVE` (instruction-file part superseded by D-37)

**Decided:** `AGENTS.md`, `CLAUDE.md`, `docs/agents/*`, `FINAL_AUDIT.md`, and
`SECURITY_AUDIT.md` are gitignored and local-only. `.gitignore` carries a whole
"Local assistant and agent-workflow configuration" block covering `.claude/`,
`.codex/`, `.cursor/`, `.continue/`, `.cline/`, `.roo/`, `.serena/`, `.aider*`,
`.copilot/`, `.windsurf/`, `GEMINI.md`, and `.github/copilot-instructions.md`.

**Previous:** `AGENTS.md`, `CLAUDE.md`, and `docs/agents/*` were tracked until
`c5db406` (2026-07-14) deleted them from the index.

**Why:** `[Inferred]` The repository is a public portfolio artifact. Tool
configuration is not part of the product, and a security audit listing live
findings should not be published while the findings are open. `d2f6c74`
gitignored `SECURITY_AUDIT.md` the same day the audit was written.

**Consequence to know about:** the richest project documentation — the hardening
inventory, the directory map, the working rules — lives in files git cannot show
you. That is exactly why this handoff set exists.

---

### D-14 · `PROJECT_STATE.md` → `PROJECT_STATUS.md` — `SUPERSEDED`

**Decided:** Delete `PROJECT_STATE.md`; later publish `PROJECT_STATUS.md` as the
single authoritative point-in-time record.

**Why:** `[Verified]` `FINAL_AUDIT.md` finding P1-12 called the stale file the
single largest hiring risk in the repo: it described *already-fixed security
holes* as the current state. The document was actively lying about the product.

**Current state:** `PROJECT_STATUS.md`, created in the v1.0.1 audit (PR #28), is
the authoritative record and is kept dated. `FINAL_AUDIT.md` and
`SECURITY_AUDIT.md` both now carry an explicit "historical snapshot" banner
telling readers to re-verify line numbers before acting.

**Evidence:** `0314934` (deleted), PR #28 (replacement).

---

### D-15 · Free-tier survival: OOM cap, keepalive, boot retry — `ACTIVE`

**Decided:** Three coupled fixes for free-hosting reality.

1. `MALLOC_ARENA_MAX=2` prepended to the gunicorn command in **both** `Procfile`
   and `render.yaml`, with `-w 1` and `--max-requests 500 --max-requests-jitter 50`.
2. A GitHub Actions `keepalive` workflow hitting `/health/db` every three days.
3. `create_all()` moved out of import time into the lifespan with a 3 × 5 s retry.

**Why:** `[Verified]` `c85fc6e`: background yfinance/pandas threads fragmented RSS
across Render's 512 MB limit and caused repeated OOM restarts.
`[Verified]` `main.py:41-43`: a momentarily unreachable DB — a paused Supabase, a
transient SSL blip — used to crash-loop the worker before it could boot.
`[Verified]` `keepalive.yml` header: it "reduces idle time but does not guarantee
that the free project cannot be paused."

**Current state:** All three in force. `/health/db` runs a real `SELECT 1` so one
call serves as both readiness probe and keep-alive.

---

### D-16 · Demo account reset on every boot, from fixed anchors — `ACTIVE`

> Fixed calendar dates superseded by the 2026-11-12 "Demo dates follow the seed day" entry.

**Decided:** A public `demo` / `demo1234` account, rebuilt to a deterministic
baseline on every backend start: two active games plus three completed/archived
ones, a sector-diversified KR/US portfolio, one FX exchange, one realized-P/L sell,
and a synthetic daily snapshot series so charts render from day one. All deletes
scoped strictly to the demo user's id. Built entirely from in-process static data
so seeding works even when yfinance is down.

**Iterations that got here:** `ab4c8f7` rebuilt the seed as session-scoped with
boot-time reset, `a4b7e79` anchored cost bases to market prices, `1be15dc`
anchored the seed FX rate to live USD/KRW, `9eab9a1` diversified the history.
The final form uses a **fixed** July 2026 anchor (`SEED_RATE = 1500.0`,
`PRIMARY_START = 2026-07-02`) rather than live values, so the demo is reproducible.

**Known caveat, accepted:** `[Verified]` a visitor mid-session can have their
demo state wiped by an unrelated deploy or a Render cold start.

---

### D-17 · Architecture deepening: five modules, behavior-preserving — `ACTIVE`

**Decided (2026-07-14, issues #1–#6):** Deepen five seams in dependency order —
canonical lifecycle first, then Legacy Portfolio compatibility, trade execution,
market-data transport, and client session-data access — without changing schema,
production data, quote source, or any user-visible behavior.

**Explicit non-goals recorded in issue #1:** no schema changes or migrations, no
removal of legacy compatibility or user-balance mirroring, no quote-source
replacement, no new features, no leaderboard, no full browser E2E infrastructure.

**Notable sub-decision — no speculative abstraction:** "A single provider does not
justify a speculative swappable abstraction. The provider module is deep without
adding a second production adapter." `market_data_provider.py` is therefore the
only module that knows about yfinance, but there is no `MarketDataProvider`
interface with one implementation.

**Current state:** All six issues closed the same day; the five modules exist and
carry the tests described in the issues.

---

### D-18 · MIT license removed; all rights reserved — `ACTIVE` (supersedes MIT)

**Decided (2026-07-31):** Delete `LICENSE`. README states: "Copyright (c) 2026
Michael Ju. All rights reserved. No license is granted… This repository is public
for portfolio review purposes only."

**Previous:** MIT, whose copyright holder had been updated as recently as
`9c55c55` (2026-07-11) — so this was a reversal, not an omission.

**Why:** `[Inferred]` A public portfolio repo is published to be *read*, not
forked and reused.

**Standing rule this creates:** never add, restore, or change a license file here
without being asked. The absence is the decision.

**Evidence:** `9c55c55` (MIT holder update), `27b0f7c` (removal), `33078f3`
(License section moved to the end of the README).

---

## 2026-08 — Hardening and release

### D-19 · Security remediation in tiers, with an adversarial second pass — `ACTIVE`

**Decided:** Work an external read-only security audit in two tiers, then
**adversarially review the fixes themselves** before merging.

**Why it matters:** `[Verified]` PR #7 records that three tier-2 commits came from
that adversarial pass, and that it found "one real gap in the market-data throttle
and **a login lockout worse than the bug originally being fixed**." The
second-order failure was the interesting one: a naive per-account login limit lets
a third party spend an owner's budget and lock them out of their own account.

**Resulting design, now load-bearing:** login charges the **per-address** ceiling
*before* password verification (bounding how many bcrypt hashes a client can
force), and charges the **per-account** budget *only on failure, after credentials
are checked*. `client_address()` trusts only the rightmost `X-Forwarded-For` hop.

**Also landed:** full dependency pinning; market-data throttling with negative
caching and FIFO-bounded caches; bounded benchmark lookback (`ge=2, le=3650`);
per-account write-path limits and a 20-active-session cap; `allow_inf_nan=False`
plus a 422 handler that strips the echoed input; `TICKER_PATTERN`; whole-share
quantities bounded to 1e9; CORS narrowed to exactly one origin with
`allow_credentials=False`; `/docs` gated on `ENABLE_DEV_TOOLS`, failing closed;
security headers on every response.

**Deployment risk flagged at the time and still true:** `FRONTEND_URL` now
*selects* the CORS origin list rather than appending to it. If it is ever unset on
Render, the deployed API allows only localhost and the live frontend is
CORS-blocked. `[Verified]` It was confirmed set on 2026-08-03.

---

### D-20 · Ended games cannot be reactivated — `ACTIVE` (closes a real hole)

**Decided:** `PATCH /game/sessions/{id}` rejects any `completed`/`archived` →
`active` transition with a 400.

**Previous:** `[Verified]` The route accepted any status in
`{active, completed, archived}` with no state-machine guard. A user could complete
a game, read the final result, PATCH back to `active` — which also reset
`completed_at` to `None` — and resume trading.

**Why:** Self-affecting only, so not a security boundary, but it made the product's
core invariant (a result is final) false.

**Current state:** `game.py` — `"Ended game sessions cannot be reactivated"`.
Reopening remains out of scope by policy, not a missing feature.

**Evidence:** `SECURITY_AUDIT.md` FINDING 14; fixed in `42cdde4`, shipped in v1.0.0.

---

### D-21 · Maintenance mode from v1.0.0; leaderboards explicitly rejected — `ACTIVE`

**Decided (2026-08-31):** Declare the planned product complete and enter
maintenance mode. Accepted work: security patches, dependency updates, regression
fixes, deployment/CI/keepalive/demo repairs, documentation corrections. Out of
scope by default: new features, another UI redesign, **leaderboards / global
ranking / social competition**, schema migrations, changes to session ownership or
trading rules, and reopening a completed or archived game.

**How firmly rejected is ranking?** `[Verified]` It appears three times: in
`MAINTENANCE.md`'s out-of-scope list, in `CLAUDE.md`/`AGENTS.md` product rules,
and in `CONTEXT.md`'s glossary, where **Benchmark** carries "_Avoid_: Ranking,
leaderboard" as forbidden vocabulary. This is not an idea awaiting time; it is a
rejected direction.

**Explicitly *not* implied:** the repo is not GitHub-archived, the demo is not
shut down, and the repo stays writable so security automation can continue.

---

### D-22 · Dependabot ignores semver-major — `ACTIVE`

**Decided:** All three Dependabot ecosystems (npm, pip, github-actions) ignore
`version-update:semver-major`. Weekly minor/patch and all security updates
continue. A regression test asserts all three ignore blocks
(`frontend/src/maintenance-config.test.js`).

**Why:** `[Verified]` PR #25 root cause — Dependabot opened `@eslint/js` 10 without
`eslint` 10, and `react-i18next` 17 without `i18next` 26. Both preview deployments
died in `npm ci` with `ERESOLVE` before the build even started. Unattended majors
arrive unpaired.

**Standing rule:** a semver-major upgrade gets its own compatibility review and its
own PR. Never merge one on Dependabot's say-so. ESLint 10 in PR #34 is the model:
moved deliberately, with the whole toolchain, in one reviewed slice.

---

### D-23 · CodeQL default setup + least-privilege workflow tokens — `ACTIVE`

**Decided:** Enable CodeQL default setup weekly for Actions, JavaScript/TypeScript,
and Python; declare `permissions: contents: read` on CI and `permissions: {}` on
the credential-free keepalive.

**Why:** The first CodeQL scan produced five alerts — two high
`js/tainted-format-string` in `frontend/src/api.js` and three medium
missing-workflow-permissions. All five closed in v1.0.2. The `api.js` fix replaced
externally controlled console format strings with constant messages plus
structured metadata.

**Note:** the workflow permission blocks are asserted by a test, so removing them
fails CI rather than silently regressing.

---

### D-24 · The "do NOT fix before release" list — mixed status

**Decided (2026-07-10, `FINAL_AUDIT.md` §5):** Twelve things were identified as
real but explicitly *not* to be fixed before freezing, on the grounds that fixing
them cost more than it bought. Recorded here because a later reader will otherwise
re-propose every one of them.

| # | Item | Reason given | Status today |
|---|---|---|---|
| 1 | Numeric/Decimal money migration | Production DDL + touches all code; violates the freeze | `DEFERRED` |
| 2 | DB constraints (CHECK, holdings unique index, FK CASCADE) | Needs migration approval; batch with the next one | `DEFERRED` |
| 3 | Full React Query migration | Multi-page refactor with zero frontend tests = no safety net | Partly done since; tests now exist |
| 4 | route→service reshuffle + helper consolidation | Tests coupled to import paths; cascading conftest edits | `DEFERRED` |
| 5 | Decompose god components (Analytics/Game/TradeModal) | Same reason | `DEFERRED` |
| 6 | Response envelope / status-code normalization | Touches every frontend consumer | `DEFERRED` |
| 7 | Remove legacy compatibility routes | A tested bridge; removal is new scope | `DEFERRED` |
| 8 | TradeModal USD hint | Trade modal is high-risk; day-1 checklist partly covers it | `ABANDONED` |
| 9 | Rate-limiting middleware | New dependency; do it post-release or at the Render edge | `ABANDONED` — solved instead with in-process helpers (D-19) |
| 10 | **git history rewrite** | **Never, on a public portfolio repo** | `EXPLICITLY REJECTED` |
| 11 | **Unarchive feature** | New scope; confirm dialog only | `EXPLICITLY REJECTED` |
| 12 | Wholesale touch-target overhaul | Visual regression risk without device QA | Partly addressed by v1.1 |

---

## 2026-08-31 → 2026-09 — v1.1 and maintenance

### D-25 · v1.1 showcase interface, approved as an exception to the freeze — `ACTIVE`

**Decided:** Run one explicitly approved interface phase *inside* maintenance mode:
a dark-first "Midnight Market" visual system, persisted light theme, bilingual
product-story authentication, contextual game shell, a motion contract honouring
`prefers-reduced-motion`, and keyboard-contained dialogs.

**Hard boundary, stated in the PR and honoured:** no backend, authentication,
schema, ownership, or trading-rule change. Presentation and navigation only.

**Why an exception at all:** `[Inferred]` The project's second purpose is portfolio
signal, and `FINAL_AUDIT.md` §7 identified presentation as the gap between "solid
junior+ project" and "artifact that carries an interview."

**Sub-decision worth keeping — `e757443` "reserve gain colors for financial
feedback":** green/red are reserved for gain/loss semantics and are not used as
generic UI accents, so a coloured chip never implies a direction it does not have.
This pairs with D-11's rule that unavailable values get no directional styling.

**Current state:** shipped as v1.1.0; the contract is written down in
`docs/UI_DESIGN.md` and asserted by Playwright.

---

### D-26 · Market page is a curated discovery set, not a ranking — `SUPERSEDED`

**Decided (PR #32):** Describe and present the Market page as a **curated
large-cap discovery set**. Keep the legacy `GET /market/top30/{market}` route name
and response shape.

**Previous:** It was described as a live market-cap ranking — which it never was;
`static_fundamentals.py` and curated lists back it.

**Why:** The audit's own framing — repository evidence must match reality. The
route name was left alone because renaming it is a client-visible break for zero
user benefit.

---

### D-27 · Explicit Portfolio access scope on the client — `ACTIVE`

**Decided (PR #34):** A selected-game route mounts a `SessionPortfolioScope` that
provides a frozen access object owning API paths, query-key identity, and the
exact trade-invalidation set. Legacy user-level access lives behind a separate
`LegacyPortfolioScope` adapter. A Portfolio query outside any scope **throws**.

**Previous:** Screens assembled their own paths and query keys, so the
legacy/session distinction leaked into every page.

**Why:** `[Inferred]` It makes the dual-path compatibility (D-07) a single explicit
seam rather than a rule every screen has to remember — and it makes the eventual
legacy retirement a deletion of one branch instead of an audit of every page.

**Companion decisions in the same slice:** shared dialog mechanics extracted to
`useDialogMechanics` (focus containment, Escape, backdrop, focus restoration —
including restoring focus after an *initially visible* dialog closes,
`35e504a`), Game Session query/screen orchestration isolated in
`useGameSessionLifecycle`, and orphaned query-key aliases removed (`9b57b66`).

---

### D-28 · Evidence must be reproducible: screenshots from fixed fixtures — `ACTIVE`

**Decided:** Every tracked README screenshot is regenerated from fixed Playwright
fixtures, non-essential chart-line animation is disabled for capture stability,
and the tracked images are hash-compared against fresh artifacts during audits.
The Portfolio fixture's displayed total was reconciled against its visible
holdings and cash, and that reconciliation is asserted before capture.

**Why:** `[Inferred]` Screenshots of production would leak real user data and could
not be reproduced; screenshots of unstable charts churn the diff. And a portfolio
screenshot whose numbers do not add up is worse than none.

**Standing rule:** captures never contain production user data.

---

### D-29 · CI installs decoupled from the npm advisory endpoint — `ACTIVE`

**Decided (PR #36):** `npm ci --no-audit` in CI. Explicit `npm audit` runs and
GitHub Dependabot monitoring stay.

**Why:** `[Verified]` The online advisory endpoint timed out and made installs
flaky; a supply-chain check should not be an availability dependency of the build.
Auditing still happens, just not inside `npm ci`.

---

## Planned but never built

### D-30 · `GET /auth/me` — `ABANDONED`

`[Conversation]` A prompt dated **2026-07-02** refers to "Phase 2 (GAP #2 rename,
GAP #3 `/auth/me`)" as work to do *after* live login was confirmed. It was never
done: `[Verified]` there is no `/auth/me` route anywhere in the backend and no
reference to one in the frontend.

**What happened instead:** the client decodes the JWT locally
(`frontend/src/auth.js` → `jwtDecode(token).sub`) and treats a parseable token as
"signed in". Consequence in §10.6 of the handoff: `exp` is never checked
client-side, so an expired token reads as authenticated until the first 401.

**If you ever add it:** `/auth/me` would also give the client a real
token-validity check, which is the cheapest fix for that flash-then-bounce
behavior.

### D-31 · "GAP #2 rename" — `UNKNOWN`

`[Conversation]` Named in the same 2026-07-02 prompt, alongside `/auth/me`, as
Phase 2 work. What was to be renamed was not recorded and cannot be recovered from
git. Flagged so a future reader does not mistake it for something that shipped.

### D-32 · Migration phase 2 — `DEFERRED`

`[Verified]` `001_session_scope.py` states it "never makes `game_session_id`
non-null in this phase" and "never creates the final holdings unique index in this
phase." The phase that would have is unwritten. It is gated on the open question
of whether any legacy (`game_session_id IS NULL`) rows still exist in production —
which has never been checked.

---

## Standing "deliberately open" decisions

> Superseded in part by "2026-11-14 — Adjudicate the standing open decisions": the first four
> rows are decided there. The last two rows stand.

`[Verified]` Carried in `PROJECT_STATUS.md`. Each needs an explicit decision or
production access; none should be silently "fixed" during maintenance.

| Item | Why it is open |
|---|---|
| JWT revocation, logout endpoint, password change | Changes the auth contract; needs an approved auth phase. |
| Login timing oracle + registration 409 enumeration | Real product/security tradeoff, never adjudicated. |
| Supabase `FORCE ROW LEVEL SECURITY` + per-table policies | Needs live database access to do safely. |
| Money as floats | Needs an approved production migration. |
| Reopening completed/archived sessions | Out of scope by policy — not a missing v1 behavior. |
| Semver-major dependency upgrades | Each needs its own compatibility review. |


## 2026-09-05 — Maintenance and portable project knowledge

### D-33 · Preserve project knowledge in Git — `ACTIVE` (handoff part superseded by D-36)

**Decided:** Track `docs/DECISIONS.md`, `docs/ROADMAP.md`, and
`docs/PROJECT_HANDOFF.md` so another checkout can recover decisions, scope,
and architecture. Agent configuration and historical internal audits remain
local-only under D-13; the optional Claude inventory is not a dependency of the
tracked handoff.

**Evidence order:** current source/tests → current Git state/history → decisions
→ roadmap → handoff → historical assistant material for context only.

### D-34 · Back up and recreate only the drifted local SQLite DB — `ACTIVE`

**Decided:** With user authorization, verify a SQLite backup outside the repository,
create a fresh DB from the existing ORM metadata, verify its schema, then replace
`backend/stock_game.db` before starting the local API. This rebuild does not run
historical migrations or change the application schema or production data.

**Verified 2026-09-05:** Backup integrity and logical contents matched the original
(3 users, 9 holdings, 13 transactions, 1 watchlist entry, 13 snapshots, 1 session).
All six recreated tables match current model columns. Old user data stays in the
backup; application startup seeds the fresh local demo account.

**Security evidence:** Gitleaks 8.30.1 with default rules and no custom exclusions,
`gitleaks git . --log-opts="--all --full-history" --redact=100`, found no leaks.
The pre-change repository had 204 reachable commits; Gitleaks reported 187 scanned
commits with patch content. This is a detector result, not proof that every possible
credential is absent. Git history was not rewritten.


### D-35 · Measured cleanup and verification audit — `ACTIVE`

**Decided 2026-09-05:** Under the approved cleanup/performance audit, bulk-load
holdings and latest snapshot timestamps when serializing session lists; resolve
one exchange rate and each unique ticker once per response. Keep cash initialization
and both user/session filters. Nullable cash is initialized in one commit and the
expired ORM instances are reloaded together. No schema or valuation formula changes.

**Evidence:** For 20 sessions holding the same ticker, an HTTP regression test
measured 42 → 4 SELECTs (including authentication), 20 → 1 price lookups. The
nullable-cash case uses 5 SELECTs. One-session responses still use 4 SELECTs.

**Client:** Only request an active summary when opened; only request saved results
for ended games. Real QueryClient tests enforce request counts, loading, errors,
and retries. The lifecycle controller now starts with 2 resource requests instead
of 4 for an active overview, and 2 instead of 3 for an ended result (excluding
shared shell/detail and benchmark requests). Ignore superseded search responses;
a browser regression reproduced old results replacing a newer query before the fix.

**Deletion:** Remove the uncalled `apiPatch`, test-only portfolio query-key aliases,
Pydantic-v1 fallback (runtime is pinned to v2 through FastAPI), duplicated snapshot
price lookup, dependency-floor tests already guaranteed by manifest + lockfile,
the uncalled market-download wrapper/cache aliases and redundant rank sort,
and the source-regex navigation checker. Keep the explicit Portfolio scopes,
legacy adapters, rate-limit caches, and ownership helpers: their contracts are
still used and behaviorally tested.

**DX:** `scripts/verify.sh` is the local/CI entrypoint. Tests force in-memory DB and
test JWT configuration; non-auth tests seed users with one reusable real password
hash. Auth and smoke tests still register/login normally. Full backend wall time
on the same machine went from 50.23 s (275 tests) to 27.10 s (278 tests); this is a
local observation, not a CI timing guarantee. CI no longer repeats smoke tests
already present in full suites. Playwright owns its server, accepts `E2E_PORT`,
and fixes the mock API URL. Deployment builds fail early without `VITE_API_URL`.


## 2026-10-28 — Agent memory

### D-36 · Agent handoff moves out of Git — `ACTIVE` (supersedes the handoff part of D-33)

**Decided (owner, 2026-10-28):** Agent session handoff and agent-environment notes
live in a private, git-ignored `.memory/` folder shared by the coding agents.
`docs/PROJECT_HANDOFF.md` is no longer tracked. `docs/DECISIONS.md`,
`docs/ROADMAP.md`, `PROJECT_STATUS.md`, and `MAINTENANCE.md` stay tracked as the
public engineering record.

### D-37 · Agent instruction files are tracked — `ACTIVE` (supersedes the instruction-file part of D-13)

**Decided (owner, 2026-10-28):** every repository tracks its `AGENTS.md`, and
`CLAUDE.md` as a single `@AGENTS.md` import, so a fresh clone carries the same
rules for every coding agent. The rest of D-13 stands: local harness folders,
`docs/agents/*`, and the audit reports stay ignored.

## 2026-11-04 — Owner-authorized quality audit

### D-38 · Repair verified security and interface defects — `ACTIVE`

**Approved (owner, 2026-11-04):** audit security, accessibility, motion,
performance, code, and complete user flows; implement accepted findings with
independent review and redeploy. This bounded quality pass preserves maintenance
mode, supported US/Korean markets, ownership, legacy compatibility, and trading
rules. It does not authorize a production schema migration or historical rewrite.

**Engineering choices:** account/session writes lock fresh rows in User →
GameSession order. Trades recheck expiry after remote lookups. Missing prices
produce unavailable valuations rather than partial totals or saved zeroes.
Realized returns remain currency-separated; mixed-currency rankings are absent.
Input bounds, a 64KiB request-body limit, and bounded, synchronized caches protect
availability. The body limit uses the installed Starlette middleware before JSON
parsing and leaves CORS/security headers on 413 responses. CI exercises
real PostgreSQL concurrency in a disposable database.

**Saved-result boundary:** list and result use the same latest saved observation,
preserving the existing first/last snapshot contract. New snapshots cannot be
written after a session ends. A saved observation may precede the last fill when
completion wins the post-trade capture race; the UI exposes its date/source.
The existing cash-only USD fallback uses current FX and is labeled accordingly.
There is no retroactive end-date cutoff or forced new valuation on completion.

**Interface:** preserve Midnight Market and its navigation. Strengthen both
themes' contrast, remove decorative movement and ambient gradients, keep dialogs
above navigation and operable in short viewports, and keep financial values
visible on mobile. Cross-tab token changes reload the app to discard old identity
and query state. Finite animations settle before automated contrast inspection.

**Dependency exception:** reviewed minimatch 11 as a targeted security override
for ESLint's transitive minimatch 10 dependency; its supported APIs and the full
lint/test/build workflow are checked. This is not an unattended major framework
upgrade. Two no-fix Python advisories remain visible: python-jose DER-public-key
HMAC confusion and python-ecdsa Minerva. The current private symmetric-secret,
HS256-only implementation does not meet their exploit prerequisites; production
secret entropy and database RLS remain unverified. D-24's deliberately open auth
and database design decisions remain open.

## 2026-11-05 — Replace python-jose with PyJWT

The owner approved closing the open dependency alerts. python-jose had a critical no-fix
advisory (DER-encoded public keys bypass the algorithm-confusion guard, Dependabot #38), so
[PR #57](https://github.com/mhju0/stock-game/pull/57) replaced it with PyJWT 2.15.1. The token
contract is unchanged: HS256 only, `sub`/`username`/`exp` claims, 7-day expiry, and a 401 with
`WWW-Authenticate: Bearer` for any invalid or expired token. The `cryptography` pin was removed
with it, which also drops ecdsa, so the python-ecdsa Minerva advisory noted on 2026-11-04 no longer
applies. Five new tests cover expiry, a missing subject and a tampered payload. This supersedes
the python-jose and ecdsa part of the 2026-11-04 dependency exception; the rest of that entry
stands. Production secret length and entropy remain unverified; PyJWT warns on HMAC keys under
32 bytes.

## 2026-11-12 — Order Idempotency-Key

A read-only trace showed that a failed post-trade snapshot never re-runs an order (the
failure is logged and the committed trade is returned as a success), but that nothing told a
resent order apart from a new one: the same buy or sell POST sent twice was filled twice.
A response lost or failed after the commit followed by the user pressing the button again was
therefore a second order.

The owner approved a durable key as a bounded exception to the maintenance rule on schema
changes. Buy and sell accept an optional `Idempotency-Key` header (8–64 characters of
`A-Z a-z 0-9 _ -`). The key is stored on the order's row in the new nullable
`transactions.client_request_id` column, in the same database transaction as the trade, with a
unique index on `(user_id, client_request_id)`. A request whose key already has a row for that
account returns the stored fill with `"replayed": true` and current balances instead of
executing; the check runs before the quote lookup and again under the user row lock. A key
reused for a different ticker, quantity, side, or session is rejected with 400. The web client
creates one key per buy/sell order and reuses it until that order succeeds or its contents change.

Limits (the exchange limit is superseded by the 2026-11-12 "Exchange Idempotency-Key" entry
below): requests without a key behave as before; currency exchange is not covered; the client
keeps the key in memory, so closing the trade ticket and submitting the same order again is a
new order. Trading rules, prices, balance checks, and session ownership are unchanged.

Deployment order matters. `backend/scripts/migrations/002_order_idempotency_key.py --apply`
must run against an existing database, after a backup, before this code is deployed there:
the column is part of the `Transaction` model, so every transaction read and write fails
without it. The migration is additive and the previous code ignores the new column.

## 2026-11-12 — Exchange Idempotency-Key

Currency exchange shares the trade mutation and the same commit-then-snapshot path as buy and
sell, so a resent exchange was converted twice. With the owner's permission to finish the work,
exchange now takes the same optional `Idempotency-Key` header and stores it in the existing
`transactions.client_request_id` column; no further schema change. A replay returns the stored
exchange (rate and converted amount from the saved row) with `"replayed": true` and current
balances. A key reused for a different currency pair, amount, session, or for a buy/sell order
is rejected with 400. The web client sends a key with every trade mutation. The other limits
of the entry above stand.

## 2026-11-12 — Demo dates follow the seed day

`[Verified]` The demo seed used fixed July 2026 dates, so its two "active" games ended on
2026-09-13 and 2026-09-30. From then on the public demo account had no playable game: the
deployed API listed both as `expired` and rejected demo trades. The seed's own comment asked for
a re-anchor before October 2026.

Demo availability repair is accepted maintenance, and the owner approved the relative form over
moving the fixed dates again. `seed_demo` now shifts every authored date by one amount so that
the authored "as of" day (2026-07-15) lands on the UTC day the seed runs. The primary game
starts 13 days before the seed and has 77 days left, the second active game has 60, the three
ended games keep their spacing, and the newest seeded record is dated the day before. Titles,
trades, quantities, prices, `SEED_RATE`, and the snapshot shape are unchanged, so the cost bases
are still July 2026 anchors and live valuations differ from them. This supersedes only the fixed
calendar dates of D-16. A process that stays up longer than 60 days without a restart would let
a game expire; the demo is reseeded at every start.

## 2026-11-12 — Market discovery uses a five-day close window

`[Verified]` At 2026-11-12 02:13 UTC the batch download for the US discovery list returned the
newest daily row empty for every symbol. With a two-day window that left one usable close, and
the provider's fallback set the previous close equal to the current one: all 30 US rows showed a
change of 0 and a price one session old. `fetch_market_closes` now requests five days and still
takes the last two usable closes, so an empty newest row or a long weekend yields a real
previous close. `[Unknown]` Why the provider returned the row empty. When it does, the list is
still one session behind; it no longer reports an invented zero change. Order prices use a
different lookup and were not affected.

## 2026-11-12 — Index the three uncovered foreign keys

The 2026-11-04 audit recorded three foreign keys without a covering index and deferred them to
an approved, measured migration. The owner approved the migration on 2026-11-12.
`[Verified]` A read-only catalog query found the same three: `transactions.game_session_id`,
`portfolio_snapshots.game_session_id`, and `watchlist.user_id`. The existing composite indexes
lead with `user_id`, so they do not serve a lookup by `game_session_id` alone, which is what the
foreign-key check on a session delete performs.

`backend/scripts/migrations/003_foreign_key_indexes.py` creates one single-column index for
each, and the models declare the same indexes so a new database matches. A test fails if a
model foreign key is added later without an index that leads with it. The migration is additive
and has no deployment order. `[Verified]` It was applied to production on 2026-11-12 after a
`pg_dump` backup; row counts were unchanged and a second check-only run reported all three
present.

No measurement was taken, and none would be meaningful: the largest of these tables held 46
rows. The indexes close the advisor finding and keep session deletes from scanning these tables
as they grow; they are not a measured speed-up. Existing indexes were left alone.

## 2026-11-14 — Apply the PostgreSQL 17.11 platform update

The 2026-11-04 audit recorded the production server at PostgreSQL 17.6 and left the 17.11
security update for a separately approved phase. Read-only checks on 2026-11-12 found none of
the conditions the update notice lists as needing action. The owner started the upgrade from
the Supabase dashboard on 2026-11-14; the project was offline while it ran.

`[Verified]` A read-only check on 2026-11-15 reported server version 17.11, unchanged row
counts in all six application tables, no invalid indexes, no orphaned session rows, and the
indexes from migrations 002 and 003 present. The deployed API passed `/health/db` and a demo
login. No application code, schema, role, or policy changed.

No `pg_dump` was taken immediately before the upgrade. The newest local dump predates it by two
days (taken before migration 003). CI already runs its PostgreSQL service on major version 17,
so no workflow change was needed.

## 2026-11-14 — Adjudicate the standing open decisions

The owner asked for the remaining open items to be settled on the agent's judgement
(2026-11-14). Four rows of the standing table are decided here. Two were small enough to fix;
two are accepted as they are, with the condition that would reopen them.

**Login timing — fixed.** `[Verified]` An unknown username skipped bcrypt, so response time
separated registered from unregistered names. Login now verifies the submitted password against
a placeholder hash when no account matches, so both paths cost one hash check. The placeholder
is the hash of a random value generated at import and discarded. The rate limits and the order
they run in are unchanged. A test counts the hash checks for both paths.

**Registration reports a taken username — accepted.** A sign-up form that takes a username has
to say when the name is taken; hiding it needs an email or other out-of-band channel this
product does not have. Registration stays behind its per-address and process rate limits.
Reopen if accounts gain an email address.

**Token revocation, logout endpoint, password change — accepted, not planned.** Tokens stay
stateless for seven days. Building revocation means a new column, a changed token contract, new
endpoints and new screens, in a product that is in maintenance, holds simulated money only, and
stores a username and a password hash and no other personal data. The operator's control is to
rotate `JWT_SECRET_KEY`, which ends every session at once. Reopen before any feature that
stores personal data or real value, or if the product leaves maintenance for general sign-up.

**Row level security and API role grants — decided.** `[Verified]` A read-only catalog query on
2026-11-14 found RLS enabled on all six tables with no policies, the tables owned by
`postgres`, and Supabase's `anon` and `authenticated` roles holding every table privilege,
including TRUNCATE, plus sequence usage. The backend connects as `postgres`; nothing in the
repository uses the Supabase Data API.

- No policies are added. With RLS enabled and no policy, the API roles are denied every row,
  which is the intended rule for a database only the backend reads.
- `FORCE ROW LEVEL SECURITY` is not set. It binds the table owner, and the backend connects as
  the owner with `BYPASSRLS`, so it would change nothing while that role is in use.
- The API roles' grants are revoked by `backend/scripts/migrations/004_revoke_api_role_grants.py`.
  RLS does not cover TRUNCATE, and without the grants a table no longer depends on RLS staying
  enabled. The migration also removes the roles from the owner's default privileges so later
  tables are not granted. It is additive in effect: no column, constraint, policy or row
  changes, and the owner and `service_role` keep their access.
- A separate least-privilege login role for the backend is not created. It needs a new
  credential in the host's environment and buys little while one service is the only client.
  Reopen if a second client or direct database access for another person is added.

**Money as floats — accepted, not planned.** Balances and prices stay binary floats. The money
is simulated, amounts are rounded for display, and the change would rewrite every money column
and every trading and valuation path, which is the highest-risk code in the product. No
rounding defect has been reported or measured. Reopen on a verified rounding defect or before
any real-value feature.

The reopening of ended sessions and semver-major upgrades keep their rows in the standing
table.

## 2026-11-14 — Migration 004 applied to production

The owner approved applying `004_revoke_api_role_grants.py` on 2026-11-14. `[Verified]` It ran
28 statements after a same-day `pg_dump` backup. A second check-only run found no privilege
left for `anon` or `authenticated` on the six tables or their sequences; row counts were
unchanged; the deployed API passed a health check, a demo login, and a throwaway account's
registration and deletion.

`[Verified]` `supabase_admin` keeps its own default privileges naming the API roles. They cover
objects that role creates, which the application's tables are not, and the migration's role
cannot alter them.

## 2026-11-30 — Demo prices follow the market

`[Verified]` On 2026-11-30 the deployed demo's primary game showed a total return of -7.56% and
a daily change of -8.73%. Its cost bases were July 2026 anchors (Samsung bought at 272,000 KRW,
trading at 188,600), and its snapshot series used a fixed 1,500 KRW/USD rate against a live
1,328, so the newest synthetic snapshot sat far above the live valuation. The second active game
showed a +6.64% one-day jump for the same reason. To a visitor it looked unmaintained.

The owner asked for a livelier demo with several game styles. Demo availability repair is
accepted maintenance; no schema, trading rule or ownership change is involved, and only the
demo user's rows are rewritten, as before. The seed now builds three active games: a
diversified KR/US core of twelve holdings, a USD-only tech book with fast rotation, and a
KRW-only dividend book. The three ended games are unchanged apart from dates. Each active-game
trade is a KRW budget and a fill price stated as a ratio of the ticker's current price. At
startup, independent lookups for each equity and USD/KRW share a five-second quote budget,
shortened if database initialization runs slowly. A slow ticker leaves completed quotes usable.
Daily snapshots run from each game's start through yesterday and pass through every
fill price. Yesterday's snapshot uses the raw equity closes and exchange rate through that date. This carries
Friday's close through the weekend and lets the first daily change after a boot reflect price
moves since the saved day when all held tickers have live quotes. Buys never spend more than
the cash on hand. Any equity quote still missing uses a static anchor dated 2026-11-27, so a daily
comparison can diverge if that ticker's live price later becomes available. Missing FX uses
the same default rate as the live valuation API. If the live build
fails, the static build replaces it. Tests stay offline and use the static anchors.

This supersedes the fixed cost bases and `SEED_RATE` of the 2026-11-12 "Demo dates follow the
seed day" entry. The demo returns now depend on the ratios in the seed, not on how far prices
have moved since an anchor date. Quote fetching can add up to five seconds to a worker boot.

## 2026-11-30 — Read-only demo and daily Popular rankings

Public demo credentials can browse the shared showcase. Every authenticated request using those
credentials is checked against the demo write policy before a mutation runs. Demo visitors see an
account-creation prompt on a write attempt. Startup creates the account when it is absent, so
maintainer edits survive restarts. Automated valuation snapshots continue on the existing schedule.

The maintainer signs in at `/login?mode=demo-maintenance` using their own account. Set both
`DEMO_OWNER_USER_ID` and `DEMO_OWNER_USERNAME` on the API deployment to the verified account.
The resulting 30-minute token can edit demo games, trade, and manage the shared watchlist. Removing
the owner settings revokes demo write access even for an unexpired token. The public demo account
itself is protected from deletion. The configured maintainer account must be disconnected from
maintenance before it can be deleted.

Popular stocks ranks 100 supported exchange listings per market from Yahoo Finance screener
market-cap values. It keeps the highest-ranked listing per issuer when multiple share classes
have the same issuer name, and excludes OTC listings. The screen shows the provider quote time
in the market's local time zone. Weekday GitHub Actions request the US ranking at 16:20 and
16:40 ET and the Korean ranking at 15:50, 16:10, and 16:50 KST. The API also refreshes on demand after
the exchange calendar's close, including early sessions and holidays. It keeps the last complete
in-process ranking during a failed refresh and checks delayed quotes again until at least 90
ranked listings report near-close or later timestamps on the target trading date. The scheduled requests retry incomplete
closing data. A cold worker needs a complete provider response to show the list.
[Yahoo screener API](https://ranaroussi.github.io/yfinance/reference/api/yfinance.screen.html)
[NYSE session hours](https://www.nyse.com/trade/trading-information)
[KRX session hours](https://global.krx.co.kr/contents/GLB/06/0602/0602010201/GLB0602010201T1.jsp)
[KRX 2026 holiday notices](https://strn.krx.co.kr/corebbs5/BHPSTRN0401/list)
[KRX 2026 delayed exam-day session](https://kind.krx.co.kr/external/2026/11/05/000141/20261105000216/99303.htm)

## 2026-12-01 — Refresh market-cap rankings on demand

The Market page labels its default list **Largest Companies by Market Cap**
(**시가총액 순위**). Opening the list or switching markets requests the ranking.
The API refreshes after the exchange's close window and reuses its in-process cache.
If a refresh fails, a running worker can still serve its last complete list and quote time.
With an empty cache, it can serve the labeled reference snapshot from the same Yahoo Finance
screener. The bundled snapshot contains 100 companies per market, from the US close of
2026-11-30 and the Korean close of 2026-12-01. A closing list or at least 90 quotes
as recent as the reference can replace it. Bundled listings are for display and do not
provide exchange eligibility evidence for trades. The browser requests the read-only
reference view if the primary request fails or is still pending after four seconds.
Visitors can retry after a refresh finishes with the reference list still visible.
Retrying the same market keeps its reference list visible. The browser stops waiting
after 90 seconds and lets the visitor retry again.

The ranking excludes Quhuo quotes whose implied share count exceeds the issuer's
post-consolidation authorized shares. [Share consolidation](https://www.sec.gov/Archives/edgar/data/1781193/000121390026078134/ea0297627-6k_quhuo.htm) · [Authorized capital](https://www.sec.gov/Archives/edgar/data/1781193/000121390026054568/ea0289522-f3a1_quhuo.htm)

Removed the ranking workflow's five weekday triggers after its first run timed out and
received two HTTP 503 responses. Ranking requests now come from visitors and API callers.
The browser backs off while a refresh is already in progress.

Render logs from 2026-12-03 show the screener failing with HTTP 401 for about 20 minutes:
Yahoo refused the session crumb that the screener and the batch quote endpoint need, so the
first fallback (PR #82, batch quotes) failed the same way. Single quotes and the Top 30 list
use chart data, which needs no crumb, and kept working. When the screener gives no usable
list, the API now re-prices the reference list's 100 companies from chart data and ranks
them with the same checks. Market cap is the reference snapshot's share count (its market
cap over its price) times the current price, so buybacks or new issues since the snapshot
are not reflected, and companies outside the reference list cannot enter the ranking until
the reference is updated. If any company's chart quote is still missing after one retry,
the API keeps the reference list.

## 2026-12-07 — Stock Time Machine onboarding and setup (Rounds 5–6)

Open with “언제부터 시작해 볼까요?” and offer any eligible date or a random date.
Show eras newest first everywhere. An era takes two taps to start. Random picks
the date and reveals it on arrival unless the player chooses Blind Mode. In
Blind Mode, the result reveals the date at the end of the run. The welcome screen leads directly to play because trying the
game is the first decision a new player needs to make.

Call setup “내 펀드 만들기” and default to numbered names such as “Fund 1”.
Ask for name, start, market and starting cash. Support custom starting amounts
of ₩1 million–₩1 billion or $1,000–$1 million. Keep duration, difficulty and
God Mode under advanced options. Use KRW for Korea and offer a base currency
choice for US and mixed games where data supports it. This keeps the common
setup short and makes the comparison currency explicit.

The first-visit guide defaults to English, offers “한국어로 보기”, and remains
available as How to Play. Use green for gains and red for losses in English,
and red for gains and blue for losses in Korean. Keep signs and text labels
in both languages so the meaning is available independently of color.

## 2026-12-07 — Stock Time Machine identity and visual direction (Round 7)

Use 주식 타임머신 / Stock Time Machine and Pretendard. Carry forward the Ink
palette and the Settings theme switch. Use locale-specific gain and loss
colors for the player's result and neutral ink for the benchmark marks.
Keep the result poster on light paper in both themes with an era-colored band.
This makes the player's result easy to pick out while the comparison and
shareable poster keep their own visual roles.

## 2026-12-07 — Same-period scoring and results (Round 7)

Replace medals with three independent stars. Award one each for preserving
starting capital, meeting the 7%-a-year pace, and strictly beating an S&P 500
price-index buy-and-hold over the same window. Count only ended, eligible
games with at least one trade. Enabling God Mode at any point permanently
disqualifies that run from stars and Records totals. Live games earn no stars.
Show active star pace in Play and completed eligible totals in Records. Lead
the result with the number
of trading days and the fund and S&P 500 returns over that period. Show
annualized figures for runs of at least a year. KOSPI remains an optional
reference for Korean games. This keeps every score tied to the actual run.

## 2026-12-07 — Price-only simulation and historical FX (Round 7)

Use daily prices without dividends, trade fees, conversion fees or tax.
Compare KRW games with the same S&P 500 holding converted using daily USD/KRW.
Use the daily close where available and the Federal Reserve H.10 noon buying
rate before December 2003, from 1981-04-13. Label the measure and use the
labeled USD benchmark only for verified windows explicitly approved for
that basis. Missing required FX makes the comparison unavailable.
Show the effect of FX by comparing the actual result with the same trades at
the frozen starting rate, alongside the S&P 500 return in USD and game
currency. This makes currency effects visible without introducing fees.
[Official H.10 daily series](https://fred.stlouisfed.org/data/DEXKOUS)

## 2026-12-07 — Historical coverage and v2 rollout (Round 7)

The approved prototype covers 24 US stocks across its full history. The
S&P 500 and some US stocks reach back to 1980, with US scenarios for the 1980 rate cycle, the 1987 crash and the 1995 boom.
Its Korea and mixed calendar starts in 2000, and KRW-based US play starts on
1981-04-13. These windows reflect the prototype's available data.

Keep Yahoo as the prototype source. Use KRX-origin Korean history, Federal
Reserve FX history and licensed US market data in production. Ship the
historical game as v2.0.0 with play available before account creation. Exclude
live play from the first Stock Time Machine release. This gives visitors a
game they can try immediately and leaves historical scoring on reproducible
data.

## 2026-12-08 — Extend verified Korean history before 2000 (Phase 4 plan)

Use licensed KRX archival data as the primary source and use the 1997 IMF
crisis window to verify the first pre-2000 scenario. Seek the earliest usable
Korean daily equity history, targeting 1980 because FnGuide publishes stock
price and corporate-action coverage from that year. Consider an enterprise
FnGuide agreement for years the KRX archive cannot supply. The playable
start date follows verified, contiguous coverage of the point-in-time
universe and all data required for the selected market and currency. This
keeps the widest defensible range without promising dates based on a
catalog listing alone.
[KRX historical stock fields](https://data.krx.co.kr/contents/MDC/MDI/outerLoader/index.cmd?screenId=MDCSTAT015) ·
[FnGuide coverage](https://help-dataguide.fnguide.com/ko/articles/%EC%A0%9C%EA%B3%B5-%EB%8D%B0%EC%9D%B4%ED%84%B0-%EC%95%88%EB%82%B4-5c5347da)

## 2026-12-08 — Historical screens, guest saves, and legacy games (Phase 4)

Historical Dashboard opens Play, Trade/Search moves into Market, and
Transactions move into Portfolio. Historical orders use FX available by the
simulated fill time, with the currency impact shown in Portfolio and Result. Historical Market
uses listings available on the simulation date and uses aliases in Blind
Mode. Historical play omits the standalone Exchange and Watchlist screens.
Play, Portfolio, Result and Records cover historical performance. The live
Market remains accessible through the legacy experience. These routes give
each part of a historical run a predictable place.

Guests can resume an isolated server-side save in the same browser and
explicitly transfer their runs when signing in or registering. Existing games
and saved results stay accessible under the same account with their original
rules. New games use the historical simulator. This gives guests a useful
first run and preserves the history of existing accounts.

Select the paid US source after verifying coverage and public display
rights for both equities and the S&P 500. Use synthetic fixtures for the
approved price and FX storage PR on disposable databases so the schema can
be verified ahead of vendor selection.

## 2026-12-09 — Isolate historical sessions from live sessions

Store historical sessions in separate manually migrated tables. The pinned
playable-window ID identifies the dataset version. Simulation start, current,
and end dates are calendar dates. Existing live sessions keep their timestamp
and lifecycle rules, allowing the live deployment to run before migration 007.
One historical session has exactly one account or guest owner. Guest credentials
are scoped to historical routes and stored only as digests. Transfer replaces
the guest owner with the authenticated account in a single transaction.

## 2026-12-09 — Historical fills, FX fallback, and saved results

The server fills at a validated close using FX available by the close’s
recorded publication time. Apply splits to held shares on their effective
date using revisions known at that date. Use raw closes for valuation and
execution. Close availability and FX stamps come from the admitted dataset.

In a verified USD-fallback window, show the USD index return as a labeled
reference. Leave the market star unscored when the fund and benchmark lack
a common currency. Use the same start and end dates for all return
calculations and save the results when the player ends the run.

Move a guest’s games and invalidate their guest credential in one transaction.
Any account can import only a guest credential it holds, and a repeat claim by
the same account succeeds without moving data twice. Historical commands
use a ledger added by migration 008 so migration 007 can ship independently.

## 2026-12-09 — Production market data admission

Korea's Financial Services Commission Stock Securities Price Information API
has public access and a Type 4 license that restricts commercial use,
modification, and redistribution to third parties. KRX's historical equity
Open API starts in 2010 and public access alone does not supply the retained
history and display permission the game needs. Neither source qualifies for
production promotion under the available terms. Start the Korean qualification
with KRX archival equity data and the 1997 sample when the rights and dated
coverage are supplied. [FSC catalog](https://www.data.go.kr/data/15094808/openapi.do) ·
[KRX coverage](https://openapi.krx.co.kr/contents/OPP/INFO/service/OPPINFO004.cmd) ·
[KRX Data Marketplace — 일별 매매정보 and 시장조치내역](https://data.krx.co.kr/contents/MDC/DATA/datasale/index.cmd?prodType=ST&viewNm=dataProdList)

FRED publishes the S&P 500 as a daily, price-only series with a limited rolling
history and an explicit third-party copyright notice. The public S&P DJI
terms require permission for a retained historical database and external
display. Sharadar's US equities price product advertises unadjusted daily
bars, ticker changes and delisted coverage starting around 1998. It is a
candidate for later windows subject to a separate game-display and data-use
license. For 1980–1997, qualify a CRSP US Stock Database enterprise license
with the same use rights. S&P DJI's historical price-index daily levels and
game-display/scoring rights are a separate dependency.
[FRED SP500](https://fred.stlouisfed.org/series/SP500) ·
[S&P licensing](https://www.spglobal.com/spdji/en/about-us/data-index-licensing/) ·
[Sharadar coverage](https://data.nasdaq.com/databases/SEP/documentation) ·
[Morningstar CRSP US Stock Databases](https://indexes.morningstar.com/research-data-products/crsp-us-stock-databases)

DEXKOUS is the Federal Reserve H.10 New York noon buying rate. The public
December 2026 download contains 5,641 non-missing observations from
1981-04-13 through 2003-11-28 on the pre-December-2003 side. The download
documents observations, without historical release vintages. Record the
retrieval time as the verified availability timestamp during backfill.
Qualify historical publication timestamps before making these rows eligible
for an as-of window. The Board's 1997 archive identifies weekly release dates
and includes dated KRW observations. Use the first release that contains each
value when assessing availability and carry for the Korean pilot. Keep any
subsequent rates subject to the separately verified daily-close rule.
[DEXKOUS](https://fred.stlouisfed.org/series/DEXKOUS) ·
[H.10 release](https://www.federalreserve.gov/releases/h10/) ·
[1997 archive](https://www.federalreserve.gov/releases/h10/1997.htm)

The Ministry of Economy and Finance publishes a one-time CSV of 15:30
USD/KRW closes starting in September 2021. Its catalog lists unrestricted
use. It is a candidate for the covered dates after its last date and release
timing are verified. It leaves the December 2003 through August 2021 gap.
The Bank of Korea public snapshot also describes Seoul interbank closing
rates, with free redistribution limited to noncommercial use under the
snapshot's terms. It was not approved as a production source.
[Ministry FX catalog](https://www.data.go.kr/data/15105540/fileData.do) ·
[Bank of Korea snapshot guidelines](https://snapshot.bok.or.kr/guideline)

The entry screen shows an explicit empty state while there are no promoted
windows and keeps a route into existing live saves. Synthetic fixture
coverage supports local and CI testing only. Yahoo stays a prototype source.

Production H.10 backfill batch 1 committed all 5,641 observations from the download
and matched every row in the check-only rerun. The 1997 Korean crisis and
2000 U.S. dot-com coverage probes returned zero passing runs. The production
historical tables contain no rights-cleared listings, prices, market calendars
or S&P 500 benchmark observations. Launch v2.0.0 with zero promoted windows.

## 2026-12-09 — God Mode cash and date tools

Server-authorized God Mode can change cash or move to another trading date
within the run. Rewinding preserves executed orders and their receipts and
clears sampled chart values after the new date. Split factors are applied in
reverse when rewinding the clock. Retain the exact share ratio so a round
trip across a split preserves quantity. A sell-all order can liquidate a
fractional position. A cash override invalidates the frozen-FX
counterfactual. These commands share the existing version and idempotency
boundary. The cash and date fields stay disabled while a God Mode command
is pending so a completed save cannot clear the next edit. A run that used
God Mode stays out of ranked records.

## 2026-12-10 — Shared Stock Time Machine entry and sign-in

Use one public entry layout for Welcome, Sign In and Register. Keep Round 7's
date and random choices when periods are playable. When there are no
qualified periods, explain what the game does and lead with access to saved
account games. Time Machine saves remain reachable from Welcome.

Sign-in from Welcome uses the existing account games destination. Sign-in
from Time Machine Settings returns to Settings, where guest transfer remains
an explicit action. Keep the read-only demo available from the standard
form and keep demo maintenance sign-in separate.

## 2026-12-10 — Stock Time Machine saved-game workspace

Open with the time-machine question about beating the market in both
languages. Use shared Round 7 visuals for the existing saved-game list,
active and ended game screens, and the pages linked from them. The wordmark
returns to Welcome. My Games remains the direct route to saved account
games. The saved-game cards use a filled Continue action for active games
and an outlined View action for ended games. Apply local market colors to
financial gains and losses and use dedicated colors for order sides and
system feedback.

## 2026-12-13 — Reverse Index and monochrome surfaces

Use the approved B mark with two separated rewind triangles inside the
price chart. Keep the same SVG in the tab, navigation and README.
Use gray values for surface depth, weight for year labels and a filled
ink button for the primary action. Keep the locale and order conventions
above. Errors use the danger color independently of market direction.

This supersedes the December 7 paper poster treatment. Results now follow
the selected theme so a dark game ends without a bright page transition.

## 2026-12-13 — Run the Playwright suite on three workers

The frontend CI step took 648 s on run 49007594444, and the frontend job is
capped at 15 minutes. Four Stock Time Machine accessibility matrix tests take
about 70 s each and ran serially with the rest of the suite on one worker.
Every Playwright test mocks the API on its own page and no file shares state
between tests, so the suite now runs on three workers and the matrix file runs
its tests in parallel. No test, viewport, route or axe tag was removed, and CI
retries stay at one.

On the same 4-core VM the full `scripts/check.sh --part frontend` went from
462 s to 199 s (Playwright alone: 7.5 to 3.1 minutes). Three consecutive full runs
with retries disabled passed 55 of 55, as did one run pinned to two cores.
These are local observations, not a CI timing guarantee. If a timing-sensitive
test turns flaky under parallel load, lower `workers` before adding retries.

The CI checkouts no longer persist the job token, the Playwright install steps
no longer claim a 20-minute limit inside a 15-minute job, and the keepalive job
has its own timeout instead of the six-hour default.

## 2026-12-16 — Engineering audit: choices made where a decision was needed

The 2026-12-15 engineering audit marked several fixes as needing an owner
decision. The owner asked for the recommended option in each case, with the
rejected alternative recorded. The audit report itself stays out of the
repository (D-13); findings that were not fixed are listed there, not here.

**Transitive dependencies.** `backend/constraints.txt` pins every package the
backend installs, and `requirements.txt` applies it with `-c`, so Render and CI
keep their install command. It is resolved for Linux and the Python in
`.python-version`; resolving for plain `3.11` selects an older `soupsieve` with
known advisories, because newer releases need 3.11.5. Regenerate it with the
command in the file's header whenever a requirement changes. Rejected: a
hash-locked `--require-hashes` file, whose platform-specific wheels break
local macOS installs.

**Usernames.** New usernames may not start or end with whitespace or contain
control, format or line-separator characters, and the reserved demo name is
compared after width and case folding. Login accepts whatever was registered,
so no existing account is locked out. Rejected: a case-insensitive unique
index, which needs a production migration. A registration that loses a race
for a name now gets the same 409 as the availability check.

**Quotes and locks.** Sell and exchange answer a resend and warm the quote
before taking the account lock, as buy already did. The read under the lock
still decides the trade, so prices, expiry checks and error responses are
unchanged. Rejected: moving the quote out of the lock entirely, which changes
the order of the expiry re-check. Portfolio reads fetch uncached quotes with at
most four workers per request. Releasing the database connection before any
provider call was not done; it is a larger change to every read route.

Later the same day the two remaining callers followed: a snapshot and a
watchlist add also ask the provider before the lock. A trade takes its
snapshot after committing, so this is the lock a second write by the same
account waited on. A snapshot whose rate cannot be fetched fails before the
lock instead of asking again under it; an ended session is still rejected
without any quote. Rejected: remembering a failed rate for a short time, which
delays recovery and belongs with the market-data rules.

**Account summary.** The account routes find their four comparison snapshots
with indexed lookups instead of loading the whole history. "Before today" is
compared in UTC in the database, which equals the old behaviour while the
database time zone is UTC. A default cap on the performance history is still
not set.

**Startup work.** The API no longer downloads the legacy top-30 lists at start
or every six hours. `/market/top30` keeps its on-request refresh and 12-hour
cache. Rejected: deleting the route, which is kept for client compatibility.

**Development funds.** With `ENABLE_DEV_TOOLS` on, add-funds and remove-funds
change the current session's cash and only that session's snapshots. The
environment gate is unchanged and any signed-in user may still call them in a
development environment. Rejected: deleting the endpoints.

**Per-stock realized profit.** `/analytics/by-stock` returns `null` for a
ticker when one of its sells has no saved profit, following the rule that an
unavailable value is never shown as zero. Rejected: a separate availability
flag per row, which widens the response for a field no page reads.

**Time machine sign-out.** A 401 for a request that carried only the account
token clears that token and returns to sign-in, as the main client does.
Rejected: merging the two HTTP clients, which belongs to a planned frontend
phase.

**Production build guard.** A build with `VERCEL_ENV=production` fails unless
`VITE_API_URL` is https on a real host and `VITE_ENABLE_DEV_TOOLS` is not
`true`. Preview, CI and local builds are unchanged.

Not changed, by recommendation: the import-time placeholder password hash
(auth timing hardening), module-level provider imports, `--max-requests 500`,
a default cap on performance history, the session reporting code in
`routes/game.py`, and the responses that answer 200 with an error body. Each
needs its own approved phase.

## 2026-12-16 — Approved follow-ups to the engineering audit

The owner approved the open items of the audit follow-up.

**Exchange during an FX outage.** The failure from the lookup before the lock is
kept and raised where the locked lookup happens, so the provider is asked once
and a missing or ended session is still reported first. A rate that was fetched
is still read again under the lock. Rejected: answering 503 before the session
checks, which would hide why a session cannot exchange.

**Unused historical guests.** Creating a guest deletes up to 50 others that are
over 30 days old, were never claimed and own no game. It runs after the
promoted-window check, so nothing is deleted while no window is promoted.
Rejected: a scheduled job, which the free host does not run reliably.

**Asset caching.** `/assets/*`, whose names carry a content hash, is immutable
for a year, and the font moved there. `/assets/` is excluded from the SPA
rewrite so a missing file is a 404 and never the page cached as an asset. Not
done: subsetting the font. A split measured 678 KB instead of 2,058 KB for
Korean, but the licence reserves the name Pretendard for unmodified versions, so
it needs the author's own subset files or another family name.

**Branch protection.** `main` requires a pull request with no approvals, on top
of the required checks, which already applied to administrators.

**Snapshot frequency.** The hourly snapshot loop first runs an hour after start,
and the free host sleeps when idle, so production histories grow mostly with
trades. The 300-snapshot break-even of the account summary is therefore reached
later than the twelve days stated with that change. It is kept because the cost
below it is about 2 ms and the time no longer grows with the history.

## 2026-12-16 — Deferred audit items: what was done and what stays

The owner approved starting the deferred items.

**Done.** Session reporting moved to `services/session_report_service.py`; tests
patch providers there, and `routes/game.py` deliberately no longer holds those
names. `return_pct` and `realized_performance` are the only return-percentage and
realized-profit rules. The trade routes share one error handler. Dashboard and
Portfolio share `compareHoldings`. yfinance and exchange_calendars load on first
use and are preloaded in a background thread at startup. A game opens from the
list's copy of the session and loads its chart data beside the status.

**Error answers.** The benchmark, stock and top-30 routes answer 503 or 404
instead of a 200 with an error field. The frontend that understands both was
deployed first, because Vercel and Render deploy separately.

**Stays as it is.**

- Ranking refresh on the request thread. The Market page already shows the dated
  reference after four seconds and retries while a refresh runs, so a background
  job would change nothing a visitor sees, and the tests pin the synchronous
  contract.
- Time-machine strings, formatters and client. The shared formatter prints
  `$1,234.50` where the time machine prints `US$1,234.50` in Korean, so merging
  them is a copy change. Its strings load only with that page; the i18n files
  load on every page.
- Analytics prints a won loss as `₩-5`, other pages as `-₩5`. Aligning it changes
  the screen and needs the owner's word.
- The three holdings valuations, service-level `HTTPException`, a remembered FX
  failure, the import-time password hash, and paging `/game/history` in SQL.

## 2026-12-26 — Share the browser tests between three CI runners

The `frontend` job took 336 s at the median and 395 s at the 90th percentile over
its last 30 passing runs, and most of that was browser tests. Splitting the
accessibility matrix into one test per view, so that the three workers finish
together, brought one run to only 318 s. The runner's processor is the limit.

CI now runs the frontend gate on three runners: the Korean matrix, the English
matrix and every other browser test (`E2E_TESTS` in `scripts/verify.sh`; unset,
everything runs on one machine as before). All three repeat the unit tests, lint
and build, about 12 s, so there is still one script to maintain. `frontend` stays
the required check and passes only when all three do. Tests in the same file may
now run side by side, because one file's 45 tests kept a single worker busy. No
test, page, view, language, theme or axe tag was removed. PR #114 lists the times of
whole CI runs: 342 s with one frontend runner, 269 s with two and 190 s with three.

Rejected: two runners, because the matrix takes about twice as long as everything
else and that runner alone took 254 s; a fourth worker, which gained only about 4%
locally (`frontend/playwright.config.js`); testing the built app instead of the dev
server, which took as long; and skipping the system package step (9 to 42 s), because
it installs fallback fonts that the layout tests can see.
