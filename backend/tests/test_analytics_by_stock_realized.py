"""Per-stock realized P/L is unknown, never zero, when a sell lost its saved profit."""

from app.models import Transaction
from tests.test_analytics import (
    analytics_patches,
    create_holding,
    create_session,
    create_transaction,
    current_user,
)


def by_stock(client, auth_headers, session):
    with analytics_patches({"KB": 1100.0, "NEW": 1100.0, "BAD": 1100.0}):
        response = client.get(f"/game/sessions/{session.id}/analytics/by-stock", headers=auth_headers)
    assert response.status_code == 200
    return {row["ticker"]: row for row in response.json()}


def test_a_sell_without_saved_profit_makes_the_total_unknown(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user)
    for ticker in ("KB", "NEW", "BAD"):
        create_holding(db_session, user, session=session, ticker=ticker)
    create_transaction(db_session, user, session=session, ticker="KB", realized_pnl=120)
    create_transaction(db_session, user, session=session, ticker="KB", realized_pnl=-20)
    create_transaction(db_session, user, session=session, ticker="KB", transaction_type="BUY")
    create_transaction(db_session, user, session=session, ticker="BAD", realized_pnl=300)
    lost = create_transaction(db_session, user, session=session, ticker="BAD", realized_pnl=10)
    create_transaction(db_session, user, session=session, ticker="BAD", realized_pnl=50)
    # The column default would turn an inserted None back into 0.0.
    db_session.query(Transaction).filter_by(id=lost.id).update({"realized_pnl": None})
    db_session.commit()

    rows = by_stock(client, auth_headers, session)

    assert (rows["KB"]["realized_pnl"], rows["KB"]["realized_trades"]) == (100, 2)
    assert (rows["NEW"]["realized_pnl"], rows["NEW"]["realized_trades"]) == (0, 0)
    assert (rows["BAD"]["realized_pnl"], rows["BAD"]["realized_trades"]) == (None, 3)
