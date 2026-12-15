"""Two registrations of one username at the same moment: one wins, the other gets 409."""

from unittest.mock import patch

from app.models import User
from app.routes import auth as auth_routes


def test_a_name_taken_between_the_check_and_the_insert_is_a_conflict(client, db_engine, db_session):
    hash_password = auth_routes.hash_password

    def rival_registers_first(password):
        # Runs after the availability check and before the insert, as a concurrent request would.
        with db_engine.begin() as connection:
            connection.execute(User.__table__.insert().values(username="racer", hashed_password="x"))
        return hash_password(password)

    with patch.object(auth_routes, "hash_password", side_effect=rival_registers_first):
        response = client.post("/auth/register", json={"username": "racer", "password": "passw0rd1"})

    assert response.status_code == 409
    assert response.json() == {"detail": "Username already taken"}
    assert db_session.query(User).filter_by(username="racer").count() == 1
    assert db_session.query(User).filter_by(username="racer").one().hashed_password == "x"
