"""Realized-profit analytics load sell rows only."""

from sqlalchemy import event

from app.models import Transaction
from tests.test_analytics import analytics_patches, create_holding, create_session, create_transaction, current_user


def loaded_types(db_session, request):
    db_session.expire_all()
    db_session.expunge_all()
    loaded = []

    def record(target, context):
        loaded.append(target.transaction_type)

    event.listen(Transaction, "load", record)
    try:
        response = request()
    finally:
        event.remove(Transaction, "load", record)
    assert response.status_code == 200
    return response.json(), loaded


def test_buys_and_exchanges_are_not_loaded_for_realized_analytics(client, db_session, registered_user, auth_headers):
    user = current_user(db_session, registered_user)
    session = create_session(db_session, user)
    create_holding(db_session, user, session=session, ticker="KB")
    for _ in range(5):
        create_transaction(db_session, user, session=session, ticker="KB", transaction_type="BUY")
        create_transaction(db_session, user, session=session, ticker="KRW/USD", transaction_type="EXCHANGE")
    create_transaction(db_session, user, session=session, ticker="KB", realized_pnl=70)
    create_transaction(db_session, user, session=session, ticker="KB", realized_pnl=-20)
    db_session.commit()
    base = f"/game/sessions/{session.id}/analytics"

    realized, realized_rows = loaded_types(db_session, lambda: client.get(f"{base}/realized", headers=auth_headers))
    assert realized_rows == ["SELL", "SELL"]
    assert (realized["total_trades"], realized["total_realized_pnl"]) == (2, 50)
    assert (realized["winning_trades"], realized["losing_trades"]) == (1, 1)

    with analytics_patches({"KB": 1100.0}):
        by_stock, stock_rows = loaded_types(db_session, lambda: client.get(f"{base}/by-stock", headers=auth_headers))
    assert stock_rows == ["SELL", "SELL"]
    assert (by_stock[0]["realized_pnl"], by_stock[0]["realized_trades"]) == (50, 2)

    for path in ("/analytics/realized", "/analytics/by-stock"):
        with analytics_patches({"KB": 1100.0}):
            _, rows = loaded_types(db_session, lambda: client.get(path, headers=auth_headers))
        # The legacy routes first probe one row to choose between session and legacy scope.
        assert len([kind for kind in rows if kind != "SELL"]) <= 1
        assert len(rows) <= 3
