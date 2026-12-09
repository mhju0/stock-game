"""Historical market data tables, on their own metadata.

These tables are not on app.database.Base, so app startup's create_all() never
creates or touches them; scripts/migrations/005_history_storage.py does.

- instruments: stable identity that survives ticker changes.
- instrument_tickers: which ticker named an instrument over [valid_from, valid_to).
- price_bars: raw (unadjusted) daily bars.
- fx_rates: daily exchange rates.
- split_events: share splits, so adjusted prices are derived, never stored.

Every data row carries provenance: provider, a revision (1, 2, ... as a
provider corrects a value) and available_at, the moment the value became
known. An as-of read picks the highest revision per provider and key with
available_at <= the as-of time; the as-of indexes lead with the key and end
with available_at for that query. PostgreSQL stores prices and rates as
fixed-precision decimals. SQLite is for development and does not guarantee
the same decimal precision.
"""

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    func,
)

# Index names are written out (Postgres truncates names over 63 characters);
# the convention names checks, foreign keys and primary keys the same on every
# dialect so the migration can compare them.
history_metadata = MetaData(
    naming_convention={
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

PRICE = Numeric(20, 6)
RATE = Numeric(24, 10)


def _provenance() -> list:
    """Provider, revision and timing columns plus their checks."""
    return [
        Column("provider", String(32), nullable=False),
        Column("revision", Integer, nullable=False, server_default="1"),
        Column("available_at", DateTime(timezone=True), nullable=False),
        Column("ingested_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        CheckConstraint("length(provider) > 0", name="provider_present"),
        CheckConstraint("revision >= 1", name="revision_positive"),
    ]


instruments = Table(
    "instruments",
    history_metadata,
    Column("id", Integer, primary_key=True),
    Column("asset_class", String(16), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("length(asset_class) > 0", name="asset_class_present"),
    CheckConstraint("length(currency) = 3", name="currency_code"),
)

instrument_tickers = Table(
    "instrument_tickers",
    history_metadata,
    Column("id", Integer, primary_key=True),
    Column("instrument_id", Integer, ForeignKey("instruments.id"), nullable=False),
    Column("venue", String(12), nullable=False),
    Column("ticker", String(20), nullable=False),
    Column("name", String(200), nullable=True),
    Column("valid_from", Date, nullable=False),
    Column("valid_to", Date, nullable=True),  # exclusive; NULL = still current
    *_provenance(),
    CheckConstraint("length(venue) > 0", name="venue_present"),
    CheckConstraint("length(ticker) > 0", name="ticker_present"),
    CheckConstraint("valid_to IS NULL OR valid_to > valid_from", name="valid_range"),
    Index("uq_instrument_tickers_revision", "venue", "ticker", "valid_from", "provider", "revision", unique=True),
    Index("ix_instrument_tickers_instrument", "instrument_id", "valid_from"),
    Index("ix_instrument_tickers_as_of", "venue", "ticker", "valid_from", "available_at"),
)

price_bars = Table(
    "price_bars",
    history_metadata,
    Column("id", Integer, primary_key=True),
    Column("instrument_id", Integer, ForeignKey("instruments.id"), nullable=False),
    Column("bar_date", Date, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("open", PRICE, nullable=True),
    Column("high", PRICE, nullable=True),
    Column("low", PRICE, nullable=True),
    Column("close", PRICE, nullable=False),
    Column("volume", BigInteger, nullable=True),
    *_provenance(),
    CheckConstraint(
        '"open" > 0 AND high > 0 AND low > 0 AND close > 0 '
        'AND "open" < 100000000000000 AND high < 100000000000000 '
        'AND low < 100000000000000 AND close < 100000000000000',
        name="prices_positive",
    ),
    CheckConstraint(
        'high >= low AND high >= "open" AND high >= close AND low <= "open" AND low <= close',
        name="price_range",
    ),
    CheckConstraint("volume IS NULL OR volume >= 0", name="volume_nonnegative"),
    CheckConstraint("length(currency) = 3", name="currency_code"),
    Index("uq_price_bars_revision", "instrument_id", "bar_date", "provider", "revision", unique=True),
    Index("ix_price_bars_as_of", "instrument_id", "bar_date", "available_at"),
)

fx_rates = Table(
    "fx_rates",
    history_metadata,
    Column("id", Integer, primary_key=True),
    Column("base_currency", String(3), nullable=False),
    Column("quote_currency", String(3), nullable=False),
    Column("rate_date", Date, nullable=False),
    Column("rate", RATE, nullable=False),
    *_provenance(),
    CheckConstraint("rate > 0 AND rate < 100000000000000", name="rate_positive"),
    CheckConstraint(
        "length(base_currency) = 3 AND length(quote_currency) = 3 AND base_currency <> quote_currency",
        name="currency_pair",
    ),
    Index(
        "uq_fx_rates_revision",
        "base_currency", "quote_currency", "rate_date", "provider", "revision",
        unique=True,
    ),
    Index("ix_fx_rates_as_of", "base_currency", "quote_currency", "rate_date", "available_at"),
)

split_events = Table(
    "split_events",
    history_metadata,
    Column("id", Integer, primary_key=True),
    Column("instrument_id", Integer, ForeignKey("instruments.id"), nullable=False),
    Column("ex_date", Date, nullable=False),
    # new shares per old share = numerator / denominator (2-for-1 is 2/1)
    Column("numerator", Integer, nullable=False),
    Column("denominator", Integer, nullable=False),
    *_provenance(),
    CheckConstraint("numerator > 0 AND denominator > 0", name="ratio_positive"),
    CheckConstraint("numerator <> denominator", name="ratio_changes"),
    Index("uq_split_events_revision", "instrument_id", "ex_date", "provider", "revision", unique=True),
    Index("ix_split_events_as_of", "instrument_id", "ex_date", "available_at"),
)

HISTORY_TABLES = tuple(table.name for table in history_metadata.sorted_tables)
