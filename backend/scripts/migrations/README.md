# Manual migrations

## 001 · Session scope (historical)

`001_session_scope.py` is the one-time additive migration that introduced session-scoped portfolios. It has already been applied to production.

Do not run this script against an existing database as part of normal development or deployment. FastAPI's startup path creates missing tables for a new local database, but it does not alter an existing schema.

If a future schema-drift investigation proves this migration is required for a specific database, take a backup first and review the script with that database's state in mind. The script remains in the repository as the historical record of that production change.

## 002 · Order Idempotency-Key

`002_order_idempotency_key.py` adds the nullable `transactions.client_request_id` column and the unique `(user_id, client_request_id)` index behind the buy/sell `Idempotency-Key` header (`docs/DECISIONS.md`, 2026-11-12).

```bash
venv/bin/python scripts/migrations/002_order_idempotency_key.py          # check-only
venv/bin/python scripts/migrations/002_order_idempotency_key.py --apply  # write
```

It reads `--database-url`, then `DATABASE_URL`, then the local SQLite file. Apply it to an existing database, after a backup, before deploying code that includes the column; the earlier code keeps working once the column exists. Rerunning it skips whatever is already in place. A new local database needs nothing: startup creates the current schema.

## 003 · Foreign-key indexes

`003_foreign_key_indexes.py` creates the three single-column indexes the models declare on `transactions.game_session_id`, `portfolio_snapshots.game_session_id`, and `watchlist.user_id` (`docs/DECISIONS.md`, 2026-11-12). It changes no column, constraint, or row.

```bash
venv/bin/python scripts/migrations/003_foreign_key_indexes.py          # check-only
venv/bin/python scripts/migrations/003_foreign_key_indexes.py --apply  # write
```

It reads the database URL the same way as 002 and skips indexes that already exist. The application works with or without these indexes, so there is no deployment order. It was applied to production on 2026-11-12 after a backup.

## 004 · Revoke API role grants

`004_revoke_api_role_grants.py` revokes the Supabase `anon` and `authenticated` roles' privileges on the six application tables and their id sequences, and removes those roles from the connecting user's default privileges for new tables and sequences (`docs/DECISIONS.md`, 2026-11-14). It changes no column, constraint, policy, or row, and leaves the owner and `service_role` alone.

```bash
venv/bin/python scripts/migrations/004_revoke_api_role_grants.py          # check-only
venv/bin/python scripts/migrations/004_revoke_api_role_grants.py --apply  # write
```

It reads the database URL the same way as 002. It does nothing on SQLite or on a PostgreSQL database without those roles, and a rerun skips what is already revoked. Run it as the table owner. The application works with or without these grants, so there is no deployment order. It was applied to production on 2026-11-14 after a backup.

## 005 · Historical price storage

`005_history_storage.py` creates five tables from `app/history_models.py`. Instruments have stable IDs. Ticker records tie a venue, ticker and name to an instrument for an effective date range with an exclusive end. Raw daily bars require a close and allow missing open, high, low and volume. FX rates are quote currency units per base currency unit. Split events store the ratio of new shares to old shares. Each observation records its provider, revision and availability time. PostgreSQL stores prices and rates as fixed-precision decimals. SQLite development databases may round values differently.

```bash
venv/bin/python scripts/migrations/005_history_storage.py          # check-only
venv/bin/python scripts/migrations/005_history_storage.py --apply  # write
```

It reads the database URL the same way as 002 and works on a new or an existing SQLite or PostgreSQL database. App startup has separate metadata. Run this script explicitly in every environment that needs historical storage. A rerun skips existing tables and checks their columns, primary keys, expected index definitions, named checks, and foreign-key targets. Resolve reported drift before applying.

On PostgreSQL it enables row-level security on the new tables and revokes direct grants to `PUBLIC`, `anon`, and `authenticated` on the new tables and their ID sequences. Run as the table owner after taking a backup. For an app rollback, leave the additive tables in place. If a database restore is needed, restore the pre-migration backup. Production application requires a separate approval.

## 006 · Historical ingestion and playable windows

`006_history_ingestion.py` creates six tables from `app/history_ingestion_models.py`, beside the 005 tables, which it leaves unchanged. Run 005 first; 006 stops if the 005 tables are missing.

- `instrument_identifiers` maps a source's stable security ID to an instrument.
- `source_manifests` and `ingest_batches` record each source file and its resumable import.
- `trading_days` records every date of a venue calendar, open or closed.
- `trading_suspensions` holds `[start, end)` suspension intervals.
- `playable_windows` records promoted date ranges with their spec and dataset pins.

```bash
venv/bin/python scripts/migrations/006_history_ingestion.py          # check-only
venv/bin/python scripts/migrations/006_history_ingestion.py --apply  # write
```

Its check-only default, rerun, drift check, row-level security and revokes work the same way as 005. Production application requires a backup and a separate approval.

### Ingesting, verifying and promoting

`scripts/ingest_history.py` runs outside the API worker; `app.main` never imports it. Each source is one CSV file with a JSON manifest that gives its provider, dataset, kind, SHA-256, row count, coverage, retrieval time and license reference. `backend/tests/fixtures/history/` has a synthetic example built by `make_fixtures.py`. Every write needs `--apply` and an explicit `--database-url`.

```bash
venv/bin/python scripts/ingest_history.py ingest MANIFEST                       # validate only
venv/bin/python scripts/ingest_history.py --database-url URL ingest MANIFEST --apply [--daily]
venv/bin/python scripts/ingest_history.py --database-url URL verify SPEC --report-out report.json
venv/bin/python scripts/ingest_history.py --database-url URL promote SPEC --report-sha256 SHA --promoted-by NAME --apply
```

- Ingest listings and calendars before suspensions, and suspensions before bars. A bar must fall on an open session of its listing venue, inside a listing interval and outside any suspension.
- A file that does not match its manifest is refused before anything is written. Any invalid row rejects the whole batch before any data row is written. A rejected batch can be retried after the cause is fixed.
- Rerunning an interrupted manifest resumes after its last committed chunk. Rerunning a committed manifest changes nothing.
- Rows are idempotent per key, provider and revision. Identical values are skipped, a new revision number adds a row, and the same revision with different values rejects the batch. A stored bar cannot be withdrawn, because PR 1 requires a positive close; validation stops bad bars before they are written.
- `--daily` accepts a file only when it continues the provider's committed coverage with no gap.
- `verify` is read-only. The spec names the venue calendars, listing provider, price-provider schedule, benchmark, FX source schedule, and the carry and availability limits. None of these has a default. FX is never carried across a source cutover. The report lists each failing day and the contiguous passing runs.
- `promote` repeats the verification under the writer lock. It requires the reviewed report's SHA-256 and refuses while any batch from the spec's providers is unfinished. The window is pinned to the highest row ID of each data table, so later revisions do not change it. The pins are global, so any newer ingest requires a fresh verification before promotion.
- PostgreSQL serializes writers with an advisory lock. SQLite is for development and relies on `BEGIN IMMEDIATE` for each transaction.

Production backfills, scheduling and promotion require separate approval.

### 007 · Historical game sessions

Run 005 and 006 and confirm that the legacy `users` table exists. Check with
`venv/bin/python scripts/migrations/007_historical_game_sessions.py`. Apply
with `--apply` after the production backup and preflight, then run check-only
again. Historical sessions store simulation dates separately from the
wall-clock dates of existing games and reference a pinned playable window.
The tables are outside app startup metadata. Existing users, live sessions,
holdings, transactions and snapshots receive no writes. New tables use
PostgreSQL RLS and revoke direct grants to PUBLIC and the Supabase API roles.
Account deletion cascades to that account’s historical saves and claimed guest
receipts. The application enables SQLite foreign-key checks on its connections.

### 008 · Historical trading ledger

After 007, check with `venv/bin/python scripts/migrations/008_historical_ledger.py`.
Run with `--apply` after its own production backup and preflight. Run check-only
again after applying. Only new position and command tables are created. An
existing account deletion cascades through that account's historical games to
their positions and command receipts. When the initial ledger schema is already
present, the check identifies a missing share-ratio column and apply adds that
nullable column. Historical quantities written by the initial schema remain
readable from the existing numeric quantity until the next position change.
