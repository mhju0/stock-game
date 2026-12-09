"""Server-owned positions and command receipts for historical play."""

from sqlalchemy import CheckConstraint, Column, Date, ForeignKey, Index, Integer, MetaData, Numeric, String, Table, Text

from app.historical_session_models import historical_game_sessions
from app.history_models import instruments

ledger_metadata = MetaData(
    naming_convention={
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

historical_positions = Table(
    "historical_positions",
    ledger_metadata,
    Column("id", Integer, primary_key=True),
    Column("session_id", ForeignKey(historical_game_sessions.c.id, ondelete="CASCADE"), nullable=False),
    Column("instrument_id", ForeignKey(instruments.c.id), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("venue", String(12), nullable=False),
    Column("quantity", Numeric(27, 12), nullable=False),
    Column("share_ratio", Text, nullable=False),
    Column("cost", Numeric(24, 8), nullable=False),
    CheckConstraint("quantity > 0 AND cost >= 0", name="position_values"),
    Index("ix_historical_positions_instrument", "instrument_id"),
    Index("uq_historical_positions_session_asset", "session_id", "instrument_id", unique=True),
)

historical_commands = Table(
    "historical_commands",
    ledger_metadata,
    Column("id", Integer, primary_key=True),
    Column("session_id", ForeignKey(historical_game_sessions.c.id, ondelete="CASCADE"), nullable=False),
    Column("key", String(64), nullable=False),
    Column("request_digest", String(64), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("sim_date", Date, nullable=False),
    Column("receipt", Text, nullable=False),
    Index("uq_historical_commands_session_key", "session_id", "key", unique=True),
    Index("ix_historical_commands_session_id", "session_id", "id"),
)
