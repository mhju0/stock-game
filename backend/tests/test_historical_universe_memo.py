"""A historical market loads its instrument universe once."""

from dataclasses import replace
from datetime import date

from sqlalchemy import event, select

from app.historical_session_models import historical_game_sessions
from app.services.history_service import historical_market
from tests.test_history_api import pinned  # noqa: F401


def statements(engine, action):
    seen = []

    def record(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        result = action()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return result, len(seen)


def test_universe_is_loaded_once_per_market(pinned, db_engine, db_session):
    session = db_session.execute(
        select(historical_game_sessions).where(historical_game_sessions.c.id == 1)
    ).mappings().one()
    market = historical_market(db_session, session)

    first, first_cost = statements(db_engine, market.universe)
    second, second_cost = statements(db_engine, market.universe)
    assert first and first_cost > 0
    assert second == first and second_cost == 0

    # Callers own what they get back.
    first[0]["symbol"] = "changed"
    first.clear()
    assert market.universe() == second
    assert market.asset(second[0]["symbol"], second[0]["venue"]) == second[0]

    # Another day is another market and is read again.
    earlier, earlier_cost = statements(db_engine, replace(market, day=date(1997, 11, 4)).universe)
    assert earlier_cost > 0
