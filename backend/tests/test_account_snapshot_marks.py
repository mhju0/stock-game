"""The account summary finds its comparison snapshots through the index.

It used to load every snapshot of the scope and pick them in Python. The
picks must not change, so each case is checked against that original logic,
on SQLite and, when a disposable database is configured, on PostgreSQL.
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event

from app.models import GameSession, PortfolioSnapshot, User
from app.routes.portfolio import _account_snapshot_marks
from app.services.portfolio_compatibility import snapshots_query
from tests.test_postgres_concurrency import pg_sessions  # noqa: F401  (fixture)

NOW = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
MIDNIGHT = NOW.replace(hour=0)


def ago(**delta):
    return NOW - timedelta(**delta)


CASES = {
    "no snapshots": [],
    "one from today": [(ago(hours=1), 100)],
    "one from an earlier day": [(ago(days=3), 100)],
    "an earlier day and today": [(ago(days=3), 100), (ago(hours=1), 130)],
    "two earlier days": [(ago(days=9), 100), (ago(days=2), 120)],
    "all older than a year": [(ago(days=500), 100), (ago(days=400), 110)],
    "one at each cutoff": [(ago(days=365), 1), (ago(days=30), 2), (ago(days=7), 3), (ago(days=6), 4)],
    "just inside each cutoff": [(ago(days=365, seconds=1), 1), (ago(days=30, seconds=1), 2), (ago(days=7, seconds=1), 3)],
    "either side of midnight": [(MIDNIGHT - timedelta(microseconds=1), 100), (MIDNIGHT, 110)],
    "only midnight and later": [(MIDNIGHT, 100), (ago(hours=1), 110)],
    "same moment twice": [(ago(days=2), 100), (ago(days=2), 105), (ago(hours=2), 110), (ago(hours=2), 115)],
    "hourly for forty days": [(ago(hours=k), 1000 + (k * 37) % 500) for k in range(40 * 24, -1, -1)],
}


def original_marks(rows, now):
    """What the route computed from the full, oldest-first list."""
    def as_utc(moment):
        return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment

    def value_at(days_ago):
        if not rows:
            return None
        cutoff = now - timedelta(days=days_ago)
        for row in rows:
            if as_utc(row.created_at) >= cutoff:
                return row.total_value_krw
        return rows[-1].total_value_krw

    previous = None
    if len(rows) >= 2:
        for row in reversed(rows):
            if as_utc(row.created_at).date() < now.date():
                previous = row
                break
    return {days: value_at(days) for days in (7, 30, 365)}, previous


def seed(db, rows, *, scoped, naive):
    user = User(username="marks", balance_krw=0, balance_usd=0)
    other = User(username="marks-other", balance_krw=0, balance_usd=0)
    db.add_all([user, other])
    db.flush()
    sessions = [
        GameSession(
            user_id=user.id, title=title, status="active", cash_krw=0, cash_usd=0, starting_balance_krw=1000,
            starting_balance_usd=0, duration_days=90, start_date=NOW, end_date=NOW + timedelta(days=90), is_active=True,
        )
        for title in ("mine", "another")
    ]
    db.add_all(sessions)
    db.flush()
    scope = sessions[0].id if scoped else None
    elsewhere = sessions[1].id

    def snapshot(user_id, session_id, moment, value):
        return PortfolioSnapshot(
            user_id=user_id, game_session_id=session_id, total_value_krw=value, total_holdings_value_krw=0,
            cash_krw=value, cash_usd=0, exchange_rate=1300,
            created_at=moment.replace(tzinfo=None) if naive else moment,
        )

    db.add_all(snapshot(user.id, scope, moment, value) for moment, value in rows)
    # Rows the scope must never pick: another portfolio of the user, and another user.
    for session_id in (elsewhere, sessions[0].id if not scoped else None):
        db.add(snapshot(user.id, session_id, ago(days=1), 9_999))
    db.add(snapshot(other.id, None, ago(days=1), 8_888))
    db.commit()
    return user.id, scope


def assert_same_marks(db, rows, *, scoped, naive):
    user_id, scope = seed(db, rows, scoped=scoped, naive=naive)
    query = snapshots_query(db, user_id, scope)
    everything = query.order_by(PortfolioSnapshot.created_at.asc(), PortfolioSnapshot.id.asc()).all()
    assert len(everything) == len(rows)
    expected_values, expected_previous = original_marks(everything, NOW)
    db.expunge_all()

    loaded, statements = [], []

    def record_row(target, _context):
        loaded.append(target)

    def record_statement(_conn, _cursor, statement, *_rest):
        statements.append(statement)

    engine = db.get_bind()
    event.listen(PortfolioSnapshot, "load", record_row)
    event.listen(engine, "before_cursor_execute", record_statement)
    try:
        values, previous = _account_snapshot_marks(snapshots_query(db, user_id, scope), NOW)
    finally:
        event.remove(PortfolioSnapshot, "load", record_row)
        event.remove(engine, "before_cursor_execute", record_statement)

    assert values == expected_values
    assert (previous.id if previous else None) == (expected_previous.id if expected_previous else None)
    if expected_previous:
        assert previous.created_at == expected_previous.created_at
        assert previous.total_value_krw == expected_previous.total_value_krw
    # One round trip, whatever the history's length, and no snapshot row loaded whole.
    assert len(statements) == 1
    assert loaded == []


@pytest.mark.parametrize("naive", [False, True], ids=["aware", "naive"])
@pytest.mark.parametrize("scoped", [True, False], ids=["session", "legacy"])
@pytest.mark.parametrize("case", CASES)
def test_marks_match_the_original_logic_on_sqlite(db_session, case, scoped, naive):
    assert_same_marks(db_session, CASES[case], scoped=scoped, naive=naive)


@pytest.mark.parametrize("naive", [False, True], ids=["aware", "naive"])
@pytest.mark.parametrize("scoped", [True, False], ids=["session", "legacy"])
def test_marks_match_the_original_logic_on_postgresql(pg_sessions, scoped, naive):  # noqa: F811
    for case, rows in CASES.items():
        with pg_sessions() as db:
            try:
                assert_same_marks(db, rows, scoped=scoped, naive=naive)
            except AssertionError as error:
                raise AssertionError(f"{case}: {error}") from error
            for model in (PortfolioSnapshot, GameSession, User):
                db.query(model).delete()
            db.commit()
