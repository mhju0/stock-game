"""Session reports read snapshot extremes from the database, not from loaded rows."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import event

from app.models import PortfolioSnapshot
from tests.test_game import create_session, current_user

VALUES = [1_000_000, 1_250_000, 900_000, 1_100_000, 1_050_000]


def add_snapshots(db_session, user, session, count=60):
    start = datetime.now(timezone.utc) - timedelta(days=5)
    for index in range(count):
        db_session.add(PortfolioSnapshot(
            user_id=user.id,
            game_session_id=session.id,
            total_value_krw=VALUES[index % len(VALUES)],
            total_holdings_value_krw=0.0,
            cash_krw=VALUES[index % len(VALUES)],
            cash_usd=0.0,
            exchange_rate=1300.0,
            created_at=start + timedelta(hours=index),
        ))


def loaded_snapshots(db_session, request):
    # The client fixture shares one session, so drop its identity map first.
    db_session.expire_all()
    db_session.expunge_all()
    loaded = []

    def record(target, context):
        loaded.append(target)

    event.listen(PortfolioSnapshot, "load", record)
    try:
        response = request()
    finally:
        event.remove(PortfolioSnapshot, "load", record)
    return response, len(loaded)


def test_summary_and_result_do_not_load_every_snapshot(client, auth_headers, registered_user, db_session):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user)
    other = create_session(db_session, user, title="Other", is_active=False)
    add_snapshots(db_session, user, session)
    db_session.add(PortfolioSnapshot(
        user_id=user.id, game_session_id=other.id, total_value_krw=9_999_999,
        total_holdings_value_krw=0.0, cash_krw=9_999_999, cash_usd=0.0, exchange_rate=1300.0,
    ))
    db_session.commit()
    session_id = session.id

    summary, summary_rows = loaded_snapshots(
        db_session, lambda: client.get(f"/game/sessions/{session_id}/summary", headers=auth_headers),
    )
    assert summary.status_code == 200
    assert summary.json()["peak_value"] == 1_250_000
    assert summary.json()["trough_value"] == 900_000
    assert summary_rows == 0

    result, result_rows = loaded_snapshots(
        db_session, lambda: client.get(f"/game/sessions/{session_id}/result", headers=auth_headers),
    )
    assert result.status_code == 200
    body = result.json()
    assert body["snapshot_count"] == 60
    assert body["peak_value_krw"] == 1_250_000
    assert body["trough_value_krw"] == 900_000
    assert body["starting_value_krw"] == VALUES[0]
    assert body["ending_value_krw"] == VALUES[59 % len(VALUES)]
    assert result_rows == 2


def test_summary_without_snapshots_falls_back_to_the_starting_value(client, auth_headers, registered_user, db_session):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user)
    db_session.commit()

    summary = client.get(f"/game/sessions/{session.id}/summary", headers=auth_headers).json()
    assert summary["peak_value"] == summary["trough_value"] == summary["starting_balance"] == 1_000_000

    result = client.get(f"/game/sessions/{session.id}/result", headers=auth_headers).json()
    assert result["snapshot_count"] == 0
    assert result["peak_value_krw"] is None and result["trough_value_krw"] is None
