"""Ingestion bookkeeping, trading calendars and playable windows, on their own metadata.

Like app/history_models.py, these tables are not on app.database.Base, so app
startup never creates them; scripts/migrations/006_history_ingestion.py does.
They sit beside the PR 1 tables (005) and leave those tables unchanged.

- instrument_identifiers: a source's stable security id (an ISIN, say) for an instrument.
- source_manifests: one row per source file: provider, kind, checksum, row count, coverage.
- ingest_batches: one per manifest; a cursor makes an interrupted import resumable.
- trading_days: a venue's calendar, every date in a calendar file, open or closed.
- trading_suspensions: [start_date, end_date) intervals when an instrument did not trade.
- playable_windows: verified date ranges promoted for play, pinned to a dataset version.

A playable window's dataset version is the highest row id of each data table at
promotion. Reads for the window ignore later rows, so revisions ingested after
promotion cannot change a run that uses it.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
)

from app.history_models import instruments

ingestion_metadata = MetaData(
    naming_convention={
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

MANIFEST_KINDS = ("listings", "calendar", "bars", "fx", "suspensions", "splits")
BATCH_MODES = ("backfill", "daily")
BATCH_STATUSES = ("running", "committed", "rejected")
WINDOW_STATUSES = ("promoted", "revoked")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _provenance() -> list:
    """Same provenance columns as the PR 1 data tables."""
    return [
        Column("provider", String(32), nullable=False),
        Column("revision", Integer, nullable=False, server_default="1"),
        Column("available_at", DateTime(timezone=True), nullable=False),
        Column("ingested_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        CheckConstraint("length(provider) > 0", name="provider_present"),
        CheckConstraint("revision >= 1", name="revision_positive"),
    ]


instrument_identifiers = Table(
    "instrument_identifiers",
    ingestion_metadata,
    Column("id", Integer, primary_key=True),
    Column("instrument_id", Integer, ForeignKey(instruments.c.id), nullable=False),
    Column("scheme", String(16), nullable=False),
    Column("value", String(32), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("length(scheme) > 0 AND length(value) > 0", name="identifier_present"),
    Index("uq_instrument_identifiers_value", "scheme", "value", unique=True),
    Index("ix_instrument_identifiers_instrument", "instrument_id"),
)

source_manifests = Table(
    "source_manifests",
    ingestion_metadata,
    Column("id", Integer, primary_key=True),
    Column("provider", String(32), nullable=False),
    Column("dataset", String(64), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("file_name", String(200), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("row_count", Integer, nullable=False),
    Column("coverage_start", Date, nullable=False),
    Column("coverage_end", Date, nullable=False),  # inclusive
    Column("retrieved_at", DateTime(timezone=True), nullable=False),
    Column("license_ref", String(200), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(_in("kind", MANIFEST_KINDS), name="kind_known"),
    CheckConstraint("length(sha256) = 64", name="sha256_length"),
    CheckConstraint("row_count >= 0", name="row_count_nonnegative"),
    CheckConstraint("coverage_end >= coverage_start", name="coverage_range"),
    CheckConstraint("length(provider) > 0 AND length(license_ref) > 0", name="source_present"),
    Index("uq_source_manifests_file", "provider", "sha256", unique=True),
    Index("ix_source_manifests_coverage", "provider", "dataset", "kind", "coverage_end"),
)

ingest_batches = Table(
    "ingest_batches",
    ingestion_metadata,
    Column("id", Integer, primary_key=True),
    Column("manifest_id", Integer, ForeignKey(source_manifests.c.id), nullable=False),
    Column("mode", String(16), nullable=False),
    Column("status", String(16), nullable=False),
    Column("rows_total", Integer, nullable=False),
    Column("next_row", Integer, nullable=False, server_default="0"),  # rows before it are written
    Column("inserted", Integer, nullable=False, server_default="0"),
    Column("unchanged", Integer, nullable=False, server_default="0"),
    Column("attempts", Integer, nullable=False, server_default="1"),
    Column("error", Text, nullable=True),
    Column("started_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(_in("mode", BATCH_MODES), name="mode_known"),
    CheckConstraint(_in("status", BATCH_STATUSES), name="status_known"),
    CheckConstraint("next_row >= 0 AND next_row <= rows_total", name="cursor_range"),
    CheckConstraint("inserted >= 0 AND unchanged >= 0 AND attempts >= 1", name="counts_nonnegative"),
    Index("uq_ingest_batches_manifest", "manifest_id", unique=True),
    Index("ix_ingest_batches_status", "status"),
)

trading_days = Table(
    "trading_days",
    ingestion_metadata,
    Column("id", Integer, primary_key=True),
    Column("venue", String(12), nullable=False),
    Column("session_date", Date, nullable=False),
    Column("is_open", Boolean, nullable=False),
    *_provenance(),
    CheckConstraint("length(venue) > 0", name="venue_present"),
    Index("uq_trading_days_revision", "venue", "session_date", "provider", "revision", unique=True),
    Index("ix_trading_days_as_of", "venue", "session_date", "available_at"),
)

trading_suspensions = Table(
    "trading_suspensions",
    ingestion_metadata,
    Column("id", Integer, primary_key=True),
    Column("instrument_id", Integer, ForeignKey(instruments.c.id), nullable=False),
    Column("start_date", Date, nullable=False),
    Column("end_date", Date, nullable=True),  # exclusive; NULL = still suspended
    Column("reason", String(200), nullable=True),
    *_provenance(),
    CheckConstraint("end_date IS NULL OR end_date > start_date", name="suspension_range"),
    Index("uq_trading_suspensions_revision", "instrument_id", "start_date", "provider", "revision", unique=True),
    Index("ix_trading_suspensions_as_of", "instrument_id", "start_date", "available_at"),
)

playable_windows = Table(
    "playable_windows",
    ingestion_metadata,
    Column("id", Integer, primary_key=True),
    Column("market", String(16), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("start_date", Date, nullable=False),
    Column("end_date", Date, nullable=False),  # inclusive
    Column("status", String(16), nullable=False),
    Column("spec", Text, nullable=False),  # canonical JSON: providers, calendars, benchmark, FX rule
    Column("pins", Text, nullable=False),  # canonical JSON: highest row id per data table
    Column("report_sha256", String(64), nullable=False),
    Column("promoted_by", String(64), nullable=False),
    Column("promoted_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(_in("status", WINDOW_STATUSES), name="status_known"),
    CheckConstraint("end_date >= start_date", name="window_range"),
    CheckConstraint("length(currency) = 3", name="currency_code"),
    CheckConstraint("length(report_sha256) = 64 AND length(promoted_by) > 0", name="promotion_recorded"),
    CheckConstraint(
        "(status = 'revoked') = (revoked_at IS NOT NULL)", name="revocation_recorded"
    ),
    Index("ix_playable_windows_market", "market", "currency", "status", "start_date"),
)

INGESTION_TABLES = tuple(table.name for table in ingestion_metadata.sorted_tables)
