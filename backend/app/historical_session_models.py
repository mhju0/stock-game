"""Historical saves use manual migration 007 and never enter the live-game ORM."""

from sqlalchemy import (
    Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer,
    MetaData, Numeric, String, Table, Text, false, func,
)

from app.history_ingestion_models import playable_windows
from app.models import User

historical_session_metadata = MetaData(
    naming_convention={
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

historical_guests = Table(
    "historical_guests",
    historical_session_metadata,
    Column("id", Integer, primary_key=True),
    Column("credential_digest", String(64), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("claimed_user_id", ForeignKey(User.__table__.c.id, ondelete="CASCADE"), nullable=True),
    CheckConstraint("length(credential_digest) = 64", name="digest_length"),
    Index("uq_historical_guests_digest", "credential_digest", unique=True),
    Index("ix_historical_guests_claimed_user", "claimed_user_id"),
)

historical_game_sessions = Table(
    "historical_game_sessions",
    historical_session_metadata,
    Column("id", Integer, primary_key=True),
    Column("user_id", ForeignKey(User.__table__.c.id, ondelete="CASCADE"), nullable=True),
    Column("guest_id", ForeignKey(historical_guests.c.id, ondelete="CASCADE"), nullable=True),
    Column("dataset_version", ForeignKey(playable_windows.c.id), nullable=False),
    Column("title", String(80), nullable=False),
    Column("market", String(16), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("scenario_id", String(64), nullable=True),
    Column("status", String(16), nullable=False, server_default="active"),
    Column("sim_start", Date, nullable=False),
    Column("sim_date", Date, nullable=False),
    Column("sim_end", Date, nullable=False),
    Column("starting_cash", Numeric(24, 8), nullable=False),
    Column("cash", Numeric(24, 8), nullable=False),
    Column("frozen_fx_cash", Numeric(24, 8), nullable=True),
    Column("god_mode", Boolean, nullable=False, server_default=false()),
    Column("god_used", Boolean, nullable=False, server_default=false()),
    Column("blind", Boolean, nullable=False, server_default=false()),
    Column("version", Integer, nullable=False, server_default="1"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("completed_at", DateTime(timezone=True), nullable=True),
    Column("result", Text, nullable=True),
    CheckConstraint("(user_id IS NULL) <> (guest_id IS NULL)", name="one_owner"),
    CheckConstraint("currency IN ('USD', 'KRW')", name="currency_known"),
    CheckConstraint("status IN ('active', 'completed', 'archived')", name="status_known"),
    CheckConstraint("sim_start <= sim_date AND sim_date <= sim_end", name="clock_bounds"),
    CheckConstraint("starting_cash > 0 AND cash >= 0", name="cash_bounds"),
    CheckConstraint("NOT god_mode OR god_used", name="god_disqualifies"),
    CheckConstraint("NOT blind OR NOT god_mode", name="blind_protects_identity"),
    CheckConstraint("version > 0", name="version_positive"),
    CheckConstraint(
        "(status = 'active' AND completed_at IS NULL AND result IS NULL) OR "
        "(status <> 'active' AND completed_at IS NOT NULL AND result IS NOT NULL)",
        name="completed_result",
    ),
    Index("ix_historical_games_user_status", "user_id", "status"),
    Index("ix_historical_games_guest_status", "guest_id", "status"),
    Index("ix_historical_games_dataset", "dataset_version"),
)

HISTORICAL_SESSION_TABLES = tuple(table.name for table in historical_session_metadata.sorted_tables)
