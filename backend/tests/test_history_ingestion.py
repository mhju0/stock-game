"""Historical ingestion, coverage verification and promotion (app/services/history_ingestion.py),
the 006 migration and scripts/ingest_history.py. Synthetic fixtures only; no network."""

import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url

from app.database import Base
import app.models  # noqa: F401  (registers the app tables on Base)
from app.history_ingestion_models import (
    INGESTION_TABLES,
    ingest_batches,
    instrument_identifiers,
    playable_windows,
    source_manifests,
)
from app.history_models import HISTORY_TABLES, history_metadata, instrument_tickers, instruments, price_bars
from app.services import history_ingestion as hi

BACKEND = Path(__file__).resolve().parents[1]
FIXTURES = BACKEND / "tests" / "fixtures" / "history"
MIGRATIONS = BACKEND / "scripts" / "migrations"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


storage_migration = _load("history_storage_migration_005", MIGRATIONS / "005_history_storage.py")
ingestion_migration = _load("history_ingestion_migration_006", MIGRATIONS / "006_history_ingestion.py")
fixtures = _load("history_fixture_builder", FIXTURES / "make_fixtures.py")
cli = _load("ingest_history_cli", BACKEND / "scripts" / "ingest_history.py")

SPEC_PATH = FIXTURES / "kr-1997-imf.spec.json"
EXPECTED_TABLES = {
    "instrument_identifiers", "source_manifests", "ingest_batches",
    "trading_days", "trading_suspensions", "playable_windows",
}


def _migrate(engine):
    with engine.begin() as conn:
        storage_migration.migrate(conn, apply=True)
    with engine.begin() as conn:
        ingestion_migration.migrate(conn, apply=True)


def _ingest_all(engine, skip=(), directory=FIXTURES):
    results = {}
    for manifest in fixtures.MANIFESTS:
        if manifest in skip:
            continue
        result = hi.ingest(engine, directory / manifest, apply=True)
        assert result.status in ("committed", "already-committed"), (manifest, result.errors)
        results[manifest] = result
    return results


def _spec(**changes):
    raw = json.loads(SPEC_PATH.read_text())
    raw.update(changes)
    return raw


def _count(engine, table):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar_one()


def _bars(engine):
    with engine.connect() as conn:
        return sorted(
            (r.instrument_id, r.bar_date, r.provider, r.revision, Decimal(str(r.close)))
            for r in conn.execute(select(price_bars))
        )


def _bar_row(security, day, close, revision=1, available_at=None):
    return {"security_id": security, "bar_date": day, "currency": "KRW", "open": None, "high": None,
            "low": None, "close": close, "volume": None, "revision": revision,
            "available_at": available_at or f"{day}T06:30:00Z"}


def _source(tmp_path, name, kind, provider, rows, coverage=(fixtures.START, fixtures.END), **kwargs):
    scheme = "fixture" if hi.KINDS[kind].has_security else None
    return fixtures.write_source(tmp_path, name, kind, provider, rows, coverage, id_scheme=scheme, **kwargs)


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'history.db'}")
    _migrate(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def loaded(engine):
    _ingest_all(engine)
    return engine


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


# --- layout ---------------------------------------------------------------------------


def test_ingestion_tables_live_outside_app_and_storage_metadata():
    assert set(INGESTION_TABLES) == EXPECTED_TABLES
    assert not EXPECTED_TABLES & set(Base.metadata.tables)
    assert not EXPECTED_TABLES & set(history_metadata.tables)


def test_api_worker_does_not_import_ingestion():
    env = {**os.environ, "JWT_SECRET_KEY": "test-only", "DATABASE_URL": "sqlite:///:memory:"}
    code = (
        "import sys, app.main\n"
        "assert 'app.services.history_ingestion' not in sys.modules\n"
        "assert not any('ingest' in getattr(r, 'path', '') for r in app.main.app.routes)\n"
        "print('ok')"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip() == "ok", out.stderr


def test_committed_fixtures_match_the_builder(tmp_path):
    fixtures.build(tmp_path)
    for path in tmp_path.iterdir():
        assert path.read_bytes() == (FIXTURES / path.name).read_bytes(), path.name


# --- 006 migration -------------------------------------------------------------------------


def test_migration_check_only_writes_nothing(tmp_path, capsys):
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    with engine.begin() as conn:
        storage_migration.migrate(conn, apply=True)
    with engine.begin() as conn:
        ingestion_migration.migrate(conn, apply=False)
    assert not EXPECTED_TABLES & set(inspect(engine).get_table_names())
    assert "--apply would create it" in capsys.readouterr().out


def test_migration_needs_the_storage_tables_first(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    with pytest.raises(SystemExit, match="run 005_history_storage.py first"):
        with engine.begin() as conn:
            ingestion_migration.migrate(conn, apply=True)
    assert inspect(engine).get_table_names() == []


def test_migration_on_existing_database_keeps_app_rows_and_reruns_cleanly(tmp_path, capsys):
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (username, hashed_password) VALUES ('existing', 'x')"))
    _migrate(engine)
    capsys.readouterr()
    with engine.begin() as conn:
        ingestion_migration.migrate(conn, apply=True)
    out = capsys.readouterr().out
    assert out.count("[skip] table") == len(EXPECTED_TABLES) and "[applied]" not in out
    assert EXPECTED_TABLES | set(HISTORY_TABLES) <= set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert conn.execute(text("SELECT username FROM users")).scalars().all() == ["existing"]


def test_migration_drift_stops_the_run(engine):
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE playable_windows"))
        conn.execute(text("CREATE TABLE playable_windows (id INTEGER PRIMARY KEY)"))
    with pytest.raises(SystemExit, match="differ from the models"):
        with engine.begin() as conn:
            ingestion_migration.migrate(conn, apply=True)


# --- the fixture pipeline ------------------------------------------------------------------


def test_fixture_pipeline_qualifies_and_promotes_without_network(engine, no_network):
    results = _ingest_all(engine)
    assert results["krx-bars.manifest.json"].inserted == 183
    spec = hi.parse_spec(_spec())
    with engine.connect() as conn:
        report = hi.verify_coverage(conn, spec)
    assert report["qualified"], report["issues"][:5]
    assert report["passing_runs"] == [["1997-11-03", "1997-12-31"]]
    assert report["game_days"] == 49  # Monday-Saturday sessions, less 25 Dec and 31 Dec

    promoted = hi.promote(engine, _spec(), report_sha256=report["sha256"], promoted_by="fixture-test")
    with engine.connect() as conn:
        window = conn.execute(select(playable_windows)).one()
        assert json.loads(window.pins) == promoted["pins"] == report["pins"]
        assert (window.start_date, window.end_date, window.status) == (date(1997, 11, 3), date(1997, 12, 31), "promoted")
        assert json.loads(window.spec)["fx"]["max_carry_days"] == 4
        assert hi.window_close(conn, window.id, "F0001", date(1997, 11, 3)) == Decimal(58200)


def test_check_only_ingest_writes_nothing(engine):
    result = hi.ingest(engine, FIXTURES / "krx-listings.manifest.json")
    assert (result.status, result.inserted) == ("check-only", 5)
    assert _count(engine, source_manifests) == 0 and _count(engine, instruments) == 0


def test_rerunning_a_committed_manifest_changes_nothing(loaded):
    before = _bars(loaded)
    again = hi.ingest(loaded, FIXTURES / "krx-bars.manifest.json", apply=True)
    assert again.status == "already-committed"
    assert _bars(loaded) == before
    assert _count(loaded, source_manifests) == len(fixtures.MANIFESTS)


def test_same_rows_in_a_new_file_are_unchanged(loaded, tmp_path):
    rows = fixtures.kr_bar_rows()[:10]
    manifest = _source(tmp_path, "resend", "bars", "fixture-krx", rows, retrieved_at="2026-12-02T00:00:00Z")
    result = hi.ingest(loaded, manifest, apply=True)
    assert (result.status, result.inserted, result.unchanged) == ("committed", 0, 10)


# --- incomplete sources and interrupted batches --------------------------------------------


def test_truncated_file_is_refused_before_any_write(engine, tmp_path):
    for path in FIXTURES.glob("krx-listings.*"):
        shutil.copy(path, tmp_path / path.name)
    data = (tmp_path / "krx-listings.csv").read_bytes()
    (tmp_path / "krx-listings.csv").write_bytes(data[: len(data) // 2])
    with pytest.raises(hi.SourceError, match="sha256"):
        hi.ingest(engine, tmp_path / "krx-listings.manifest.json", apply=True)
    assert _count(engine, source_manifests) == 0 and _count(engine, ingest_batches) == 0


def test_row_count_and_header_must_match_the_manifest(engine, tmp_path):
    manifest_path = _source(tmp_path, "listings", "listings", "fixture-krx", fixtures.listing_rows())
    manifest = json.loads(manifest_path.read_text())
    manifest_path.write_text(json.dumps({**manifest, "row_count": 6}))
    with pytest.raises(hi.SourceError, match="has 5 rows, manifest says 6"):
        hi.ingest(engine, manifest_path, apply=True)

    csv_path = tmp_path / "listings.csv"
    body = csv_path.read_text().replace("security_id,", "security,", 1)
    csv_path.write_text(body)
    manifest_path.write_text(json.dumps({**manifest, "sha256": hashlib.sha256(body.encode()).hexdigest()}))
    with pytest.raises(hi.SourceError, match="header"):
        hi.ingest(engine, manifest_path, apply=True)
    assert _count(engine, ingest_batches) == 0


def test_interrupted_batch_resumes_to_the_same_rows_as_a_clean_run(tmp_path):
    clean = create_engine(f"sqlite:///{tmp_path / 'clean.db'}")
    crashed = create_engine(f"sqlite:///{tmp_path / 'crashed.db'}")
    for engine in (clean, crashed):
        _migrate(engine)
        _ingest_all(engine, skip={"krx-bars.manifest.json"})
    hi.ingest(clean, FIXTURES / "krx-bars.manifest.json", apply=True, chunk_size=50)

    class Crash(Exception):
        pass

    def crash_after_two(batch_id, next_row):
        if next_row == 100:
            raise Crash

    with pytest.raises(Crash):
        hi.ingest(crashed, FIXTURES / "krx-bars.manifest.json", apply=True, chunk_size=50, on_chunk=crash_after_two)
    with crashed.connect() as conn:
        batch = conn.execute(select(ingest_batches).order_by(ingest_batches.c.id.desc())).first()
    assert (batch.status, batch.next_row, batch.inserted) == ("running", 100, 100)
    assert len(_bars(crashed)) == len(_bars(clean)) - 83

    resumed = hi.ingest(crashed, FIXTURES / "krx-bars.manifest.json", apply=True, chunk_size=50)
    assert (resumed.status, resumed.inserted, resumed.unchanged) == ("committed", 183, 0)
    assert _bars(crashed) == _bars(clean)
    with crashed.connect() as conn:
        batch = conn.execute(select(ingest_batches).where(ingest_batches.c.id == batch.id)).one()
    assert (batch.attempts, batch.next_row) == (2, 183)


def test_rejected_batch_writes_nothing_and_can_be_retried(engine):
    early = hi.ingest(engine, FIXTURES / "krx-bars.manifest.json", apply=True)
    assert early.status == "rejected" and "ingest its listing first" in early.errors[0]
    assert _count(engine, price_bars) == 0
    with engine.connect() as conn:
        assert conn.execute(select(ingest_batches.c.status, ingest_batches.c.error)).one().error

    _ingest_all(engine, skip={"krx-bars.manifest.json"})
    retried = hi.ingest(engine, FIXTURES / "krx-bars.manifest.json", apply=True)
    assert (retried.status, retried.inserted) == ("committed", 183)
    with engine.connect() as conn:
        assert conn.execute(select(ingest_batches.c.attempts).where(ingest_batches.c.id == retried.batch_id)).scalar_one() == 2


def test_same_file_with_a_different_manifest_is_refused(loaded, tmp_path):
    for path in FIXTURES.glob("krx-listings.*"):
        shutil.copy(path, tmp_path / path.name)
    manifest = json.loads((tmp_path / "krx-listings.manifest.json").read_text())
    (tmp_path / "krx-listings.manifest.json").write_text(json.dumps({**manifest, "license_ref": "other"}))
    with pytest.raises(hi.IngestionError, match="different manifest"):
        hi.ingest(loaded, tmp_path / "krx-listings.manifest.json", apply=True)


# --- duplicates, conflicts and revisions --------------------------------------------------


def test_duplicate_rows_in_one_file_are_written_once(loaded, tmp_path):
    row = _bar_row("F0001", "1997-11-04", "61000", revision=2, available_at="1997-11-05T00:00:00Z")
    result = hi.ingest(loaded, _source(tmp_path, "dup", "bars", "fixture-krx", [row, dict(row)]), apply=True)
    assert (result.status, result.inserted, result.unchanged) == ("committed", 1, 1)


def test_conflicting_rows_in_one_file_reject_the_batch(loaded, tmp_path):
    before = _bars(loaded)
    rows = [_bar_row("F0001", "1997-11-04", "61000", revision=2),
            _bar_row("F0001", "1997-11-04", "61500", revision=2),
            _bar_row("F0001", "1997-11-05", "61000", revision=2)]
    result = hi.ingest(loaded, _source(tmp_path, "conflict", "bars", "fixture-krx", rows), apply=True)
    assert result.status == "rejected" and "conflicts with an earlier row" in result.errors[0]
    assert _bars(loaded) == before


def test_changed_value_under_a_stored_revision_rejects_the_batch(loaded, tmp_path):
    before = _bars(loaded)
    rows = [_bar_row("F0001", "1997-11-05", "1"), _bar_row("F0001", "1997-11-04", "99999")]
    result = hi.ingest(loaded, _source(tmp_path, "restated", "bars", "fixture-krx", rows), apply=True)
    assert result.status == "rejected"
    assert any("already stored with different values" in e for e in result.errors)
    assert _bars(loaded) == before


def test_new_revision_is_added_and_as_of_reads_respect_availability(loaded, tmp_path):
    rows = [_bar_row("F0001", "1997-11-04", "58000", revision=2, available_at="1997-11-20T00:00:00Z")]
    result = hi.ingest(loaded, _source(tmp_path, "rev2", "bars", "fixture-krx", rows), apply=True)
    assert (result.status, result.inserted) == ("committed", 1)
    with loaded.connect() as conn:
        f1 = conn.execute(select(instrument_identifiers.c.instrument_id).where(instrument_identifiers.c.value == "F0001")).scalar_one()
        cond = (price_bars.c.instrument_id == f1, price_bars.c.bar_date == date(1997, 11, 4))
        latest = hi.latest_rows(conn, price_bars, *cond, key=("instrument_id", "bar_date"))
        early = hi.latest_rows(conn, price_bars, *cond, key=("instrument_id", "bar_date"),
                               as_of=datetime(1997, 11, 10, tzinfo=timezone.utc))
    assert [(r.revision, Decimal(str(r.close))) for r in latest] == [(2, Decimal(58000))]
    assert [r.revision for r in early] == [1]


def test_revision_after_promotion_does_not_change_the_window(loaded, tmp_path):
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    window_id = hi.promote(loaded, _spec(), report_sha256=report["sha256"], promoted_by="t")["window_id"]
    with loaded.connect() as conn:
        before = hi.window_close(conn, window_id, "F0001", date(1997, 11, 4))

    rows = [_bar_row("F0001", "1997-11-04", "12345", revision=2, available_at="1997-11-04T07:00:00Z")]
    assert hi.ingest(loaded, _source(tmp_path, "late", "bars", "fixture-krx", rows), apply=True).status == "committed"
    with loaded.connect() as conn:
        assert hi.window_close(conn, window_id, "F0001", date(1997, 11, 4)) == before != Decimal(12345)
        latest = hi.latest_rows(conn, price_bars, price_bars.c.close == Decimal(12345), key=("instrument_id", "bar_date"))
        assert len(latest) == 1
        assert hi.verify_coverage(conn, hi.parse_spec(_spec()))["sha256"] != report["sha256"]


def test_late_correction_keeps_the_day_playable(loaded, tmp_path):
    """A revision published weeks later does not make the original day unavailable;
    the window keeps reading the revision known at the time."""
    rows = [_bar_row("F0001", "1997-11-04", "58000", revision=2, available_at="1997-11-20T00:00:00Z")]
    assert hi.ingest(loaded, _source(tmp_path, "rev2", "bars", "fixture-krx", rows), apply=True).status == "committed"
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    assert report["qualified"], report["issues"]
    window = hi.promote(loaded, _spec(), report_sha256=report["sha256"], promoted_by="t")["window_id"]
    with loaded.connect() as conn:
        assert hi.window_close(conn, window, "F0001", date(1997, 11, 4)) == Decimal(60600)


# --- listings, delistings, suspensions and calendars ---------------------------------------


def test_delisting_revision_keeps_the_listing_open_before_it_was_known(loaded):
    with loaded.connect() as conn:
        f2 = conn.execute(select(instrument_identifiers.c.instrument_id).where(instrument_identifiers.c.value == "F0002")).scalar_one()
        cond = instrument_tickers.c.instrument_id == f2
        key = ("venue", "ticker", "valid_from")
        before = hi.latest_rows(conn, instrument_tickers, cond, key=key, as_of=datetime(1997, 12, 9, tzinfo=timezone.utc))
        after = hi.latest_rows(conn, instrument_tickers, cond, key=key, as_of=datetime(1997, 12, 11, tzinfo=timezone.utc))
    assert [(r.revision, r.valid_to) for r in before] == [(1, None)]
    assert [(r.revision, r.valid_to) for r in after] == [(2, date(1997, 12, 15))]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (_bar_row("F0002", "1997-12-16", "30000"), "not listed on 1997-12-16"),  # after delisting
        (_bar_row("F0003", "1997-11-15", "15000"), "not listed on 1997-11-15"),  # before its IPO
        (_bar_row("F0004", "1997-12-03", "7000"), "suspended on 1997-12-03"),
        (_bar_row("F0001", "1997-11-09", "60000"), "KRX was closed on 1997-11-09"),  # a Sunday
        (_bar_row("F0001", "1997-12-25", "60000"), "KRX was closed on 1997-12-25"),
        ({**_bar_row("F0001", "1997-11-04", "60000"), "currency": "USD"}, "differs from instrument currency"),
        (_bar_row("F0001", "1997-11-04", "60000.1234567"), "more than 6 decimal places"),
        (_bar_row("F0001", "1997-11-04", "60000", available_at="1997-11-02T00:00:00Z"), "before the bar's trading day"),
    ],
)
def test_invalid_bars_reject_the_batch(loaded, tmp_path, row, message):
    before = _bars(loaded)
    ok = _bar_row("F0001", "1997-11-04", "60000", revision=3)
    result = hi.ingest(loaded, _source(tmp_path, "bad", "bars", "fixture-krx", [ok, row]), apply=True)
    assert result.status == "rejected" and any(message in e for e in result.errors), result.errors
    assert _bars(loaded) == before


def test_saturday_sessions_and_ipo_day_are_accepted(loaded):
    with loaded.connect() as conn:
        saturdays = conn.execute(
            select(func.count()).select_from(price_bars).where(price_bars.c.bar_date == date(1997, 11, 8))
        ).scalar_one()
    assert saturdays == 3  # F0001, F0002, F0004; F0003 lists on 17 Nov


def test_bar_without_a_calendar_is_rejected(engine, tmp_path):
    _ingest_all(engine, skip={"krx-calendar.manifest.json", "krx-bars.manifest.json"})
    result = hi.ingest(engine, FIXTURES / "krx-bars.manifest.json", apply=True)
    assert result.status == "rejected" and "no KRX calendar" in result.errors[0]


def test_calendar_file_must_list_every_date_in_its_coverage(engine, tmp_path):
    rows = [r for r in fixtures.calendar_rows("KRX", fixtures.krx_open) if r["session_date"] != "1997-11-10"]
    result = hi.ingest(engine, _source(tmp_path, "cal", "calendar", "fixture-krx", rows), apply=True)
    assert result.status == "rejected" and "lists 65 of the 66 dates" in result.errors[0]


def test_missing_suspension_record_breaks_contiguous_coverage(engine):
    _ingest_all(engine, skip={"krx-suspensions.manifest.json"})
    with engine.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    assert not report["qualified"]
    assert {(i["date"], i["code"], i["detail"]) for i in report["issues"]} == {
        (f"1997-12-0{d}", "bar_missing", "F0004") for d in range(1, 7)
    }
    assert report["passing_runs"] == [["1997-11-03", "1997-11-30"], ["1997-12-07", "1997-12-31"]]
    assert report["earliest_start_ending_at_end"] == "1997-12-07"


def test_missing_calendar_days_fail_verification(loaded):
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec(end="1998-01-05")))
    assert {i["code"] for i in report["issues"]} == {"calendar_missing"}
    assert report["earliest_start_ending_at_end"] is None


def test_bar_known_too_late_is_unavailable(loaded):
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec(bar_availability_hours=6)))
    # KRX closes at 06:30Z and the US benchmark at 21:00Z; neither is known six hours in.
    assert {i["code"] for i in report["issues"]} == {"bar_not_yet_available", "benchmark_missing"}


# --- FX availability ---------------------------------------------------------------------


def test_fx_gap_beyond_the_carry_limit_fails(engine, tmp_path):
    _ingest_all(engine, skip={"h10-usdkrw.manifest.json"})
    rows = [r for r in fixtures.fx_rows() if not "1997-12-08" <= r["rate_date"] <= "1997-12-12"]
    assert hi.ingest(engine, _source(tmp_path, "fx", "fx", "fixture-h10", rows), apply=True).status == "committed"
    with engine.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    failing = sorted({i["date"] for i in report["issues"] if i["code"] == "fx_missing"})
    # Friday 5 Dec carries for four days (6-9 Dec); 10-13 Dec have nothing within four days.
    assert failing == ["1997-12-10", "1997-12-11", "1997-12-12", "1997-12-13"]


def test_fx_known_too_late_is_unavailable(loaded):
    raw = _spec()
    # Each rate is published the next afternoon; with no carry, no day has a known rate.
    raw["fx"] = {**raw["fx"], "availability_hours": 24, "max_carry_days": 0}
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(raw))
    assert not report["qualified"] and {i["code"] for i in report["issues"]} == {"fx_missing"}


def test_fx_schedule_gap_is_reported(loaded):
    raw = _spec()
    raw["fx"] = {**raw["fx"], "schedule": [{"provider": "fixture-h10", "from": "1981-04-13", "to": "1997-12-01"}]}
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(raw))
    assert report["passing_runs"] == [["1997-11-03", "1997-11-30"]]
    assert {i["code"] for i in report["issues"]} == {"fx_schedule_gap"}


def test_fx_does_not_carry_across_a_source_cutover(engine, tmp_path):
    """H.10 ends Friday 28 Nov 2003; the Seoul close series starts Monday 1 Dec but
    has no rate that day. The H.10 rate is within the carry limit, yet it is not used."""
    start, end = date(2003, 11, 24), date(2003, 12, 5)
    krx = lambda d: d.weekday() < 5  # noqa: E731
    sources = [
        _source(tmp_path, "l", "listings", "p-krx", [fixtures.listing_rows()[0]], (start, end)),
        _source(tmp_path, "s", "listings", "p-us", fixtures.benchmark_listing_rows(), (start, end)),
        _source(tmp_path, "kc", "calendar", "p-krx", fixtures.calendar_rows("KRX", krx, start, end), (start, end)),
        _source(tmp_path, "uc", "calendar", "p-us", fixtures.calendar_rows("US-INDEX", krx, start, end), (start, end)),
        _source(tmp_path, "kb", "bars", "p-krx",
                [_bar_row("F0001", d.isoformat(), "500000") for d in fixtures.days(start, end) if krx(d)], (start, end)),
        _source(tmp_path, "ub", "bars", "p-us",
                [{**_bar_row("SPX", d.isoformat(), "1060"), "currency": "USD"} for d in fixtures.days(start, end) if krx(d)],
                (start, end)),
        _source(tmp_path, "h10", "fx", "p-h10",
                [r for r in fixtures.fx_rows(start, date(2003, 11, 28))], (start, end)),
        _source(tmp_path, "bok", "fx", "p-bok",
                [{**r, "rate": "1190.0000"} for r in fixtures.fx_rows(date(2003, 12, 2), end)], (start, end)),
    ]
    for manifest in sources:
        assert hi.ingest(engine, manifest, apply=True).status == "committed", manifest
    raw = {
        **_spec(), "start": "2003-11-24", "end": "2003-12-05",
        "calendars": {"KRX": "p-krx", "US-INDEX": "p-us"}, "listing_provider": "p-krx",
        "prices": [{"provider": "p-krx", "from": "1956-03-03", "to": None}],
        "benchmark": {"security_id": "SPX", "provider": "p-us", "venue": "US-INDEX", "max_carry_days": 4},
        "fx": {"base": "USD", "quote": "KRW", "max_carry_days": 4, "availability_hours": 48,
               "schedule": [{"provider": "p-h10", "from": "1981-04-13", "to": "2003-12-01"},
                            {"provider": "p-bok", "from": "2003-12-01", "to": None}]},
    }
    with engine.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(raw))
    assert report["issues"] == [{"date": "2003-12-01", "code": "fx_missing", "detail": "p-bok"}]


def test_missing_benchmark_bar_on_an_open_session_is_not_carried(engine, tmp_path):
    _ingest_all(engine, skip={"us-index-bars.manifest.json"})
    rows = [r for r in fixtures.spx_bar_rows() if r["bar_date"] != "1997-11-12"]
    assert hi.ingest(engine, _source(tmp_path, "spx", "bars", "fixture-us", rows), apply=True).status == "committed"
    with engine.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    assert report["issues"] == [{"date": "1997-11-12", "code": "benchmark_missing", "detail": "1997-11-12"}]


def test_benchmark_carries_across_its_closed_days(loaded):
    """KRX trades on Saturdays and on US Thanksgiving; the benchmark uses the prior US session."""
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    assert report["qualified"]
    raw = _spec()
    raw["benchmark"] = {**raw["benchmark"], "max_carry_days": 0}
    with loaded.connect() as conn:
        strict = hi.verify_coverage(conn, hi.parse_spec(raw))
    failing = {i["date"] for i in strict["issues"]}
    assert "1997-11-27" in failing and "1997-11-08" in failing
    assert {i["code"] for i in strict["issues"]} == {"benchmark_missing"}


def test_usd_benchmark_fallback_must_be_explicit(loaded):
    with loaded.connect() as conn:
        no_rule = hi.verify_coverage(conn, hi.parse_spec(_spec(fx=None)))
        labeled = hi.verify_coverage(conn, hi.parse_spec(_spec(fx=None, benchmark_fallback="usd_labeled")))
    assert not no_rule["qualified"] and "usd_labeled" in no_rule["spec_problems"][0]
    assert labeled["qualified"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda raw: raw.pop("fx"), "must state fx"),
        (lambda raw: raw["fx"].pop("max_carry_days"), "fx.max_carry_days is required"),
        (lambda raw: raw["fx"].pop("availability_hours"), "fx.availability_hours is required"),
        (lambda raw: raw["benchmark"].pop("max_carry_days"), "benchmark.max_carry_days is required"),
        (lambda raw: raw.pop("bar_availability_hours"), "bar_availability_hours is required"),
        (lambda raw: raw["fx"]["schedule"].append({"provider": "x", "from": "2003-01-01"}), "overlap"),
        (lambda raw: raw["calendars"].pop("US-INDEX"), "no provider for ['US-INDEX']"),
    ],
)
def test_spec_rules_have_no_defaults(change, message):
    raw = _spec()
    change(raw)
    with pytest.raises(hi.IngestionError, match=message.replace("[", r"\[").replace("]", r"\]")):
        hi.parse_spec(raw)


# --- daily mode ----------------------------------------------------------------------------


def test_daily_append_must_follow_the_committed_coverage(engine, tmp_path):
    _ingest_all(engine, skip={"h10-usdkrw.manifest.json"})

    def fx_file(name, start, end):
        return _source(tmp_path, name, "fx", "fixture-h10", fixtures.fx_rows(start, end), (start, end),
                       dataset="usd-krw")

    first = fx_file("first", date(1997, 10, 27), date(1997, 11, 28))
    with pytest.raises(hi.IngestionError, match="needs a committed backfill"):
        hi.ingest(engine, first, mode="daily", apply=True)
    assert hi.ingest(engine, first, apply=True).status == "committed"
    with pytest.raises(hi.IngestionError, match="leaving a gap"):
        hi.ingest(engine, fx_file("gap", date(1997, 12, 2), date(1997, 12, 3)), mode="daily", apply=True)
    with pytest.raises(hi.IngestionError, match="not after the committed coverage"):
        hi.ingest(engine, fx_file("old", date(1997, 11, 20), date(1997, 11, 28)), mode="daily", apply=True)
    nxt = hi.ingest(engine, fx_file("next", date(1997, 11, 29), date(1997, 12, 1)), mode="daily", apply=True)
    assert (nxt.status, nxt.inserted) == ("committed", 1)  # 1 Dec; the weekend has no rate
    with engine.connect() as conn:
        assert conn.execute(select(ingest_batches.c.mode).where(ingest_batches.c.id == nxt.batch_id)).scalar_one() == "daily"


# --- promotion --------------------------------------------------------------------------


def test_promotion_requires_the_reviewed_report(loaded):
    with pytest.raises(hi.IngestionError, match="data changed since review"):
        hi.promote(loaded, _spec(), report_sha256="0" * 64, promoted_by="t")
    assert _count(loaded, playable_windows) == 0


def test_unqualified_range_cannot_be_promoted(loaded):
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec(end="1998-01-05")))
    with pytest.raises(hi.IngestionError, match="does not qualify"):
        hi.promote(loaded, _spec(end="1998-01-05"), report_sha256=report["sha256"], promoted_by="t")


def test_unfinished_batch_blocks_promotion(loaded, tmp_path):
    rows = [_bar_row("F0001", "1997-11-04", "1000", revision=5), _bar_row("F0001", "1997-11-05", "1000", revision=5)]

    def stop(batch_id, next_row):
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        hi.ingest(loaded, _source(tmp_path, "half", "bars", "fixture-krx", rows), apply=True, chunk_size=1, on_chunk=stop)
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    with pytest.raises(hi.IngestionError, match="unfinished batches"):
        hi.promote(loaded, _spec(), report_sha256=report["sha256"], promoted_by="t")


def test_overlapping_windows_need_a_revocation(loaded):
    with loaded.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
    first = hi.promote(loaded, _spec(), report_sha256=report["sha256"], promoted_by="t")["window_id"]
    with pytest.raises(hi.IngestionError, match=f"window {first} already covers"):
        hi.promote(loaded, _spec(), report_sha256=report["sha256"], promoted_by="t")
    hi.revoke(loaded, first)
    with loaded.connect() as conn:
        assert hi.window_close(conn, first, "F0001", date(1997, 11, 3)) is None
    second = hi.promote(loaded, _spec(), report_sha256=report["sha256"], promoted_by="t")["window_id"]
    assert second != first
    with pytest.raises(hi.IngestionError, match="not a promoted window"):
        hi.revoke(loaded, first)


# --- CLI ---------------------------------------------------------------------------------


def test_cli_writes_need_apply_and_an_explicit_database_url(engine, tmp_path, monkeypatch, capsys):
    url = str(engine.url)
    monkeypatch.setenv("DATABASE_URL", url)
    manifest = str(FIXTURES / "krx-listings.manifest.json")
    assert cli.run(["ingest", manifest, "--apply"]) == 2
    assert "explicit --database-url" in capsys.readouterr().err
    assert cli.run(["ingest", manifest]) == 0  # check-only reads DATABASE_URL
    assert _count(engine, instruments) == 0
    assert cli.run(["--database-url", url, "ingest", manifest, "--apply"]) == 0
    assert _count(engine, instruments) == 4  # F0002 has two listing revisions
    assert cli.run(["--database-url", url, "promote", str(SPEC_PATH), "--report-sha256", "0" * 64,
                    "--promoted-by", "t"]) == 2


def test_cli_verify_and_promote_round_trip(loaded, tmp_path, capsys):
    url = str(loaded.url)
    out = tmp_path / "report.json"
    assert cli.run(["--database-url", url, "verify", str(SPEC_PATH), "--report-out", str(out)]) == 0
    sha = json.loads(out.read_text())["sha256"]
    assert json.loads(capsys.readouterr().out)["sha256"] == sha
    assert cli.run(["--database-url", url, "promote", str(SPEC_PATH), "--report-sha256", sha,
                    "--promoted-by", "fixture", "--apply"]) == 0
    capsys.readouterr()
    assert cli.run(["--database-url", url, "status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert len(status["batches"]) == len(fixtures.MANIFESTS) and status["windows"][0]["status"] == "promoted"


# --- PostgreSQL (disposable database only) -------------------------------------------------


@pytest.fixture
def pg_engine():
    url = os.environ.get("AUDIT_POSTGRES_URL")
    if not url:
        pytest.skip("AUDIT_POSTGRES_URL is required for disposable PostgreSQL checks")
    parsed = make_url(url)
    assert parsed.host in {"127.0.0.1", "localhost"} and parsed.database == "stock_game_audit"
    schema = "audit_" + uuid4().hex
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA {schema} GRANT ALL ON TABLES TO PUBLIC"))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield engine, schema
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        admin.dispose()


def test_postgres_migration_hardens_only_the_new_tables(pg_engine, capsys):
    engine, schema = pg_engine
    _migrate(engine)
    with engine.connect() as conn:
        for table in EXPECTED_TABLES:
            relation = f"{schema}.{table}"
            assert conn.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid = CAST(:t AS regclass)"),
                                {"t": relation}).scalar_one()
            assert not conn.execute(text("SELECT has_table_privilege('public', :t, 'SELECT')"), {"t": relation}).scalar_one()
        assert ingestion_migration.hardening_statements(conn) == []
    capsys.readouterr()
    with engine.begin() as conn:
        ingestion_migration.migrate(conn, apply=False)
    assert "[applied]" not in capsys.readouterr().out


def test_postgres_pipeline_keeps_exact_decimals_and_promotes(pg_engine):
    engine, _ = pg_engine
    _migrate(engine)
    _ingest_all(engine)
    with engine.connect() as conn:
        report = hi.verify_coverage(conn, hi.parse_spec(_spec()))
        rate = conn.execute(text("SELECT rate FROM fx_rates ORDER BY rate_date DESC LIMIT 1")).scalar_one()
    assert report["qualified"] and rate == Decimal("1752.5000000000")
    window = hi.promote(engine, _spec(), report_sha256=report["sha256"], promoted_by="pg")["window_id"]
    with engine.connect() as conn:
        assert hi.window_close(conn, window, "F0003", date(1997, 11, 17)) == Decimal(15150)


def test_postgres_resume_after_interruption(pg_engine):
    engine, _ = pg_engine
    _migrate(engine)
    _ingest_all(engine, skip={"krx-bars.manifest.json"})

    def stop(batch_id, next_row):
        if next_row == 60:
            raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        hi.ingest(engine, FIXTURES / "krx-bars.manifest.json", apply=True, chunk_size=30, on_chunk=stop)
    assert _count(engine, price_bars) == 60 + 46
    result = hi.ingest(engine, FIXTURES / "krx-bars.manifest.json", apply=True, chunk_size=30)
    assert (result.status, result.inserted) == ("committed", 183)
    assert _count(engine, price_bars) == 183 + 46


def test_postgres_concurrent_ingesters_write_each_row_once(pg_engine):
    engine, schema = pg_engine
    _migrate(engine)
    _ingest_all(engine, skip={"krx-bars.manifest.json"})
    url = engine.url
    results, errors = [], []

    def run():
        worker = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
        try:
            results.append(hi.ingest(worker, FIXTURES / "krx-bars.manifest.json", apply=True, chunk_size=20).status)
        except Exception as exc:  # surfaced below
            errors.append(exc)
        finally:
            worker.dispose()

    threads = [threading.Thread(target=run) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors and sorted(results) == ["already-committed", "already-committed", "committed"]
    assert _count(engine, price_bars) == 183 + 46
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(ingest_batches)).scalar_one() == len(fixtures.MANIFESTS)


def test_postgres_rejects_a_restated_revision(pg_engine, tmp_path):
    engine, _ = pg_engine
    _migrate(engine)
    _ingest_all(engine)
    rows = [_bar_row("F0001", "1997-11-04", "1")]
    result = hi.ingest(engine, _source(tmp_path, "restated", "bars", "fixture-krx", rows), apply=True)
    assert result.status == "rejected"
    assert _count(engine, price_bars) == 183 + 46
