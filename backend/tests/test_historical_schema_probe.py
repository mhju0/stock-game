"""The historical schema is inspected until it is first found, not per request."""

from sqlalchemy import event

from tests.test_historical_gameplay import API, gameplay  # noqa: F401
from tests.test_history_api import bearer, pinned  # noqa: F401


def schema_probes(engine, request):
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = request()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return response, [s for s in statements if s.lstrip().upper().startswith("PRAGMA")]


def test_schema_is_probed_once_per_database(gameplay, db_engine):
    client = gameplay
    first, first_probes = schema_probes(db_engine, lambda: client.get(API, headers=bearer()))
    assert first.status_code == 200
    assert first_probes

    for request in (
        lambda: client.get(API, headers=bearer()),
        lambda: client.get(f"{API}/windows"),
        lambda: client.get("/history/universe?session_id=1", headers=bearer()),
    ):
        response, probes = schema_probes(db_engine, request)
        assert response.status_code == 200
        assert probes == []


def test_missing_schema_is_asked_again(client, db_engine):
    """A negative answer is never remembered, so a migration needs no restart."""
    for _ in range(2):
        response, probes = schema_probes(db_engine, lambda: client.get(f"{API}/windows"))
        assert response.json() == {"windows": []}
        assert probes
        assert client.post(f"{API}/guest").status_code == 503
