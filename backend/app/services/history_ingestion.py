"""Historical data ingestion, coverage verification and playable-window promotion.

Runs from scripts/ingest_history.py, never from the API worker: app.main does not
import this module. Sources are local files described by a JSON manifest; no
network access happens here.

Ingestion
    A manifest names one CSV file, its provider, kind, SHA-256, row count and
    coverage. The file is checked against the manifest before anything is
    written, then every row is validated against the database (listing
    intervals, trading calendars, suspensions, revisions). Any invalid row
    rejects the whole batch before a data row is written. Valid batches are
    written in chunks; each chunk commits with the batch cursor, so a crash
    resumes after the last committed chunk. Rerunning a committed manifest is
    a no-op.

    Writes are idempotent per (key, provider, revision): the same values again
    are skipped; a new revision number adds a row; the same revision with
    different values is a conflict that rejects the batch.

Verification and promotion
    A spec names the market, game currency, date range, venues and their
    calendar providers, the price provider schedule, the listing provider, the
    benchmark and the FX rule. There are no defaults for the FX schedule,
    carry-forward limits or availability hours; they are recorded on the
    window. A day passes when every listed, unsuspended instrument has a bar,
    the benchmark has a value and FX is available. Promotion re-verifies under
    the writer lock, requires the reviewed report hash, and pins the window to
    the highest row id of each data table.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from sqlalchemy import Numeric, func, insert, select, text, update
from sqlalchemy.engine import Connection, Engine

from app.history_ingestion_models import (
    BATCH_MODES,
    MANIFEST_KINDS,
    ingest_batches,
    instrument_identifiers,
    playable_windows,
    source_manifests,
    trading_days,
    trading_suspensions,
)
from app.history_models import fx_rates, instrument_tickers, instruments, price_bars, split_events

# The single-writer lock key for pg_advisory_lock ("stockgam" as an int64).
WRITER_LOCK_KEY = 0x73746F636B67616D
CURRENCY = re.compile(r"^[A-Z]{3}$")
MAX_ERRORS_RECORDED = 20

# Tables whose highest id pins a playable window's dataset version.
PINNED_TABLES = {
    "instrument_tickers": instrument_tickers,
    "price_bars": price_bars,
    "fx_rates": fx_rates,
    "split_events": split_events,
    "trading_days": trading_days,
    "trading_suspensions": trading_suspensions,
}


class IngestionError(Exception):
    """A problem the operator must fix; nothing further was written."""


class SourceError(IngestionError):
    """The source file does not match its manifest (missing, truncated, altered)."""


class ConflictError(IngestionError):
    """A row repeats an existing revision with different values."""


# --- sources ---------------------------------------------------------------------


@dataclass(frozen=True)
class KindSpec:
    table: Any
    columns: tuple[str, ...]  # CSV header, in order
    key: tuple[str, ...]  # table columns identifying an observation (plus provider, revision)
    values: tuple[str, ...]  # table columns compared for idempotency
    dates: tuple[str, ...]  # columns that must fall inside the manifest coverage
    has_security: bool = True


KINDS: dict[str, KindSpec] = {
    "listings": KindSpec(
        instrument_tickers,
        ("security_id", "venue", "ticker", "name", "currency", "asset_class", "valid_from", "valid_to",
         "revision", "available_at"),
        ("venue", "ticker", "valid_from"),
        ("instrument_id", "name", "valid_to", "available_at"),
        (),
    ),
    "calendar": KindSpec(
        trading_days,
        ("venue", "session_date", "is_open", "revision", "available_at"),
        ("venue", "session_date"),
        ("is_open", "available_at"),
        ("session_date",),
        has_security=False,
    ),
    "bars": KindSpec(
        price_bars,
        ("security_id", "bar_date", "currency", "open", "high", "low", "close", "volume", "revision",
         "available_at"),
        ("instrument_id", "bar_date"),
        ("currency", "open", "high", "low", "close", "volume", "available_at"),
        ("bar_date",),
    ),
    "fx": KindSpec(
        fx_rates,
        ("base_currency", "quote_currency", "rate_date", "rate", "revision", "available_at"),
        ("base_currency", "quote_currency", "rate_date"),
        ("rate", "available_at"),
        ("rate_date",),
        has_security=False,
    ),
    "suspensions": KindSpec(
        trading_suspensions,
        ("security_id", "start_date", "end_date", "reason", "revision", "available_at"),
        ("instrument_id", "start_date"),
        ("end_date", "reason", "available_at"),
        ("start_date",),
    ),
    "splits": KindSpec(
        split_events,
        ("security_id", "ex_date", "numerator", "denominator", "revision", "available_at"),
        ("instrument_id", "ex_date"),
        ("numerator", "denominator", "available_at"),
        ("ex_date",),
    ),
}


@dataclass(frozen=True)
class Manifest:
    path: Path
    provider: str
    dataset: str
    kind: str
    file: str
    sha256: str
    row_count: int
    coverage_start: date
    coverage_end: date
    retrieved_at: datetime
    license_ref: str
    id_scheme: str | None

    @property
    def source_path(self) -> Path:
        return self.path.parent / self.file


def _utc(value: datetime) -> datetime:
    """Aware UTC; naive values (SQLite reads) are taken as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_instant(raw: str, label: str) -> datetime:
    try:
        value = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{label} is not an ISO timestamp: {raw!r}") from None
    if value.tzinfo is None:
        raise ValueError(f"{label} needs a UTC offset: {raw!r}")
    return _utc(value)


def _parse_date(raw: str, label: str) -> date:
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{label} is not an ISO date: {raw!r}") from None


def load_manifest(path: str | Path) -> Manifest:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SourceError(f"cannot read manifest {path}: {exc}") from None
    required = ("provider", "dataset", "kind", "file", "sha256", "row_count", "coverage", "retrieved_at",
                "license_ref")
    missing = [name for name in required if name not in raw]
    if missing:
        raise SourceError(f"manifest {path.name} is missing {missing}")
    if raw["kind"] not in MANIFEST_KINDS:
        raise SourceError(f"manifest {path.name} has unknown kind {raw['kind']!r}")
    if Path(raw["file"]).name != raw["file"]:
        raise SourceError(f"manifest {path.name} must name a file beside it, not a path")
    if not re.fullmatch(r"[0-9a-f]{64}", str(raw["sha256"])):
        raise SourceError(f"manifest {path.name} sha256 must be 64 lowercase hex characters")
    if not isinstance(raw["row_count"], int) or raw["row_count"] < 0:
        raise SourceError(f"manifest {path.name} row_count must be a non-negative integer")
    for name in ("provider", "dataset", "license_ref"):
        if not isinstance(raw[name], str) or not raw[name].strip():
            raise SourceError(f"manifest {path.name} {name} must be a non-empty string")
    if len(raw["provider"]) > 32:
        raise SourceError(f"manifest {path.name} provider is longer than 32 characters")
    try:
        start = _parse_date(raw["coverage"]["start"], "coverage.start")
        end = _parse_date(raw["coverage"]["end"], "coverage.end")
        retrieved_at = _parse_instant(raw["retrieved_at"], "retrieved_at")
    except (KeyError, TypeError, ValueError) as exc:
        raise SourceError(f"manifest {path.name}: {exc}") from None
    if end < start:
        raise SourceError(f"manifest {path.name} coverage ends before it starts")
    id_scheme = raw.get("id_scheme")
    if KINDS[raw["kind"]].has_security and not (isinstance(id_scheme, str) and 0 < len(id_scheme) <= 16):
        raise SourceError(f"manifest {path.name} needs an id_scheme of 1-16 characters for {raw['kind']}")
    return Manifest(path, raw["provider"], raw["dataset"], raw["kind"], raw["file"], raw["sha256"],
                    raw["row_count"], start, end, retrieved_at, raw["license_ref"], id_scheme)


def read_rows(manifest: Manifest) -> list[dict[str, str]]:
    """The source rows, after checking checksum, header and row count."""
    try:
        data = manifest.source_path.read_bytes()
    except OSError as exc:
        raise SourceError(f"cannot read {manifest.file}: {exc}") from None
    digest = hashlib.sha256(data).hexdigest()
    if digest != manifest.sha256:
        raise SourceError(f"{manifest.file} sha256 is {digest}, manifest says {manifest.sha256}")
    try:
        text_data = data.decode("utf-8")
    except UnicodeDecodeError:
        raise SourceError(f"{manifest.file} is not UTF-8") from None
    reader = csv.DictReader(text_data.splitlines())
    expected = list(KINDS[manifest.kind].columns)
    if reader.fieldnames != expected:
        raise SourceError(f"{manifest.file} header is {reader.fieldnames}, expected {expected}")
    rows = list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise SourceError(f"{manifest.file} has a row with the wrong number of fields")
    if len(rows) != manifest.row_count:
        raise SourceError(f"{manifest.file} has {len(rows)} rows, manifest says {manifest.row_count}")
    return rows


# --- row parsing -------------------------------------------------------------------


def _scale(column) -> int | None:
    return column.type.scale if isinstance(column.type, Numeric) else None


def _decimal(raw: str, column, label: str, optional: bool = False) -> Decimal | None:
    if raw == "" and optional:
        return None
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ValueError(f"{label} is not a number: {raw!r}") from None
    if not value.is_finite():
        raise ValueError(f"{label} is not finite")
    scale = _scale(column)
    if scale is not None and value != value.quantize(Decimal(1).scaleb(-scale)):
        raise ValueError(f"{label} has more than {scale} decimal places: {raw}")
    return value


def _int(raw: str, label: str, optional: bool = False) -> int | None:
    if raw == "" and optional:
        return None
    if not re.fullmatch(r"-?\d+", raw or ""):
        raise ValueError(f"{label} is not an integer: {raw!r}")
    return int(raw)


def _currency(raw: str, label: str) -> str:
    if not CURRENCY.match(raw or ""):
        raise ValueError(f"{label} is not a 3-letter currency code: {raw!r}")
    return raw


def _text(raw: str, label: str, limit: int, optional: bool = False) -> str | None:
    if raw == "" and optional:
        return None
    if not raw or len(raw) > limit:
        raise ValueError(f"{label} must be 1-{limit} characters")
    return raw


def parse_row(kind: str, raw: dict[str, str]) -> dict[str, Any]:
    """Typed column values for one CSV row; raises ValueError with the reason."""
    out: dict[str, Any] = {}
    out["revision"] = _int(raw["revision"], "revision")
    if out["revision"] < 1:
        raise ValueError("revision must be at least 1")
    out["available_at"] = _parse_instant(raw["available_at"], "available_at")
    if KINDS[kind].has_security:
        out["security_id"] = _text(raw["security_id"], "security_id", 32)

    if kind == "listings":
        out["venue"] = _text(raw["venue"], "venue", 12)
        out["ticker"] = _text(raw["ticker"], "ticker", 20)
        out["name"] = _text(raw["name"], "name", 200, optional=True)
        out["currency"] = _currency(raw["currency"], "currency")
        out["asset_class"] = _text(raw["asset_class"], "asset_class", 16)
        out["valid_from"] = _parse_date(raw["valid_from"], "valid_from")
        out["valid_to"] = _parse_date(raw["valid_to"], "valid_to") if raw["valid_to"] else None
        if out["valid_to"] is not None and out["valid_to"] <= out["valid_from"]:
            raise ValueError("valid_to must be after valid_from")
    elif kind == "calendar":
        out["venue"] = _text(raw["venue"], "venue", 12)
        out["session_date"] = _parse_date(raw["session_date"], "session_date")
        if raw["is_open"] not in ("true", "false"):
            raise ValueError(f"is_open must be true or false: {raw['is_open']!r}")
        out["is_open"] = raw["is_open"] == "true"
    elif kind == "bars":
        c = price_bars.c
        out["bar_date"] = _parse_date(raw["bar_date"], "bar_date")
        out["currency"] = _currency(raw["currency"], "currency")
        for name in ("open", "high", "low"):
            out[name] = _decimal(raw[name], c[name], name, optional=True)
        out["close"] = _decimal(raw["close"], c.close, "close")
        out["volume"] = _int(raw["volume"], "volume", optional=True)
        prices = [out[name] for name in ("open", "high", "low", "close") if out[name] is not None]
        if any(price <= 0 or price >= Decimal("1e14") for price in prices):
            raise ValueError("prices must be positive and below 1e14")
        high, low = out["high"], out["low"]
        if high is not None and any(p > high for p in prices):
            raise ValueError("high is below another price")
        if low is not None and any(p < low for p in prices):
            raise ValueError("low is above another price")
        if out["volume"] is not None and out["volume"] < 0:
            raise ValueError("volume is negative")
        # A close cannot be known before its trading day starts anywhere (UTC+14).
        if out["available_at"] < datetime.combine(out["bar_date"], datetime.min.time(), timezone.utc) - timedelta(hours=14):
            raise ValueError("available_at is before the bar's trading day")
    elif kind == "fx":
        out["base_currency"] = _currency(raw["base_currency"], "base_currency")
        out["quote_currency"] = _currency(raw["quote_currency"], "quote_currency")
        if out["base_currency"] == out["quote_currency"]:
            raise ValueError("base and quote currency are the same")
        out["rate_date"] = _parse_date(raw["rate_date"], "rate_date")
        out["rate"] = _decimal(raw["rate"], fx_rates.c.rate, "rate")
        if not Decimal(0) < out["rate"] < Decimal("1e14"):
            raise ValueError("rate must be positive and below 1e14")
        if out["available_at"] < datetime.combine(out["rate_date"], datetime.min.time(), timezone.utc) - timedelta(hours=14):
            raise ValueError("available_at is before the rate date")
    elif kind == "suspensions":
        out["start_date"] = _parse_date(raw["start_date"], "start_date")
        out["end_date"] = _parse_date(raw["end_date"], "end_date") if raw["end_date"] else None
        if out["end_date"] is not None and out["end_date"] <= out["start_date"]:
            raise ValueError("end_date must be after start_date")
        out["reason"] = _text(raw["reason"], "reason", 200, optional=True)
    elif kind == "splits":
        out["ex_date"] = _parse_date(raw["ex_date"], "ex_date")
        out["numerator"] = _int(raw["numerator"], "numerator")
        out["denominator"] = _int(raw["denominator"], "denominator")
        if out["numerator"] <= 0 or out["denominator"] <= 0 or out["numerator"] == out["denominator"]:
            raise ValueError("split ratio must be positive and change the share count")
    return out


def _normalized(table, column: str, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _utc(value)
    scale = _scale(table.c[column])
    if scale is not None:
        return Decimal(str(value)).quantize(Decimal(1).scaleb(-scale))
    if isinstance(value, bool) or column == "is_open":
        return bool(value)
    return value


def _value_tuple(spec: KindSpec, record: dict[str, Any]) -> tuple:
    return tuple(_normalized(spec.table, name, record.get(name)) for name in spec.values)


# --- database reads -----------------------------------------------------------------


def _latest(rows: Iterable[Any], key: Callable[[Any], tuple]) -> dict[tuple, Any]:
    """The highest revision of each key."""
    best: dict[tuple, Any] = {}
    for row in rows:
        k = key(row)
        if k not in best or row.revision > best[k].revision:
            best[k] = row
    return best


def latest_rows(
    conn: Connection,
    table,
    *conditions,
    key: tuple[str, ...],
    as_of: datetime | None = None,
    pin: int | None = None,
) -> list[Any]:
    """The highest revision per key and provider among rows known at as_of and at or below pin."""
    query = select(table).where(*conditions)
    if as_of is not None:
        query = query.where(table.c.available_at <= as_of)
    if pin is not None:
        query = query.where(table.c.id <= pin)
    rows = conn.execute(query).all()
    if as_of is not None and conn.dialect.name == "sqlite":
        rows = [row for row in rows if _utc(row.available_at) <= _utc(as_of)]
    return list(_latest(rows, lambda r: tuple(getattr(r, name) for name in key) + (r.provider,)).values())


def _security_map(conn: Connection, scheme: str, values: Iterable[str]) -> dict[str, Any]:
    values = sorted(set(values))
    if not values:
        return {}
    rows = conn.execute(
        select(instrument_identifiers.c.value, instruments.c.id, instruments.c.currency, instruments.c.asset_class)
        .join(instruments, instruments.c.id == instrument_identifiers.c.instrument_id)
        .where(instrument_identifiers.c.scheme == scheme, instrument_identifiers.c.value.in_(values))
    ).all()
    return {row.value: row for row in rows}


def _existing(conn: Connection, spec: KindSpec, provider: str, records: list[dict[str, Any]]) -> dict[tuple, tuple]:
    """(key..., revision) -> normalized values for stored rows matching the records' keys."""
    keyed = [r for r in records if all(r.get(name) is not None for name in spec.key)]
    if not keyed:
        return {}
    table = spec.table
    conditions = [table.c.provider == provider]
    for name in spec.key:
        values = {r[name] for r in keyed}
        if isinstance(next(iter(values)), date):
            conditions.append(table.c[name].between(min(values), max(values)))
        else:
            conditions.append(table.c[name].in_(sorted(values)))
    wanted = {tuple(r[name] for name in spec.key) for r in keyed}
    found: dict[tuple, tuple] = {}
    for row in conn.execute(select(table).where(*conditions)):
        k = tuple(getattr(row, name) for name in spec.key)
        if k in wanted:
            found[k + (row.revision,)] = _value_tuple(spec, row._mapping)
    return found


# --- planning and validation --------------------------------------------------------


@dataclass
class Plan:
    manifest: Manifest
    records: list[dict[str, Any]]  # one per source row, in file order
    errors: list[str] = field(default_factory=list)
    inserts: int = 0
    unchanged: int = 0


def _covered(intervals: list[tuple[date, date | None]], day: date) -> bool:
    return any(start <= day and (end is None or day < end) for start, end in intervals)


def plan_batch(conn: Connection, manifest: Manifest, raw_rows: list[dict[str, str]]) -> Plan:
    """Parse and validate every row against the database without writing."""
    spec = KINDS[manifest.kind]
    plan = Plan(manifest, [])
    for index, raw in enumerate(raw_rows):
        line = index + 2
        try:
            record = parse_row(manifest.kind, raw)
        except ValueError as exc:
            plan.errors.append(f"line {line}: {exc}")
            plan.records.append({})
            continue
        record["_line"] = line
        if record["available_at"] > manifest.retrieved_at:
            plan.errors.append(f"line {line}: available_at is after the file was retrieved")
        for name in spec.dates:
            if not manifest.coverage_start <= record[name] <= manifest.coverage_end:
                plan.errors.append(f"line {line}: {name} {record[name]} is outside the manifest coverage")
        plan.records.append(record)
    if plan.errors:
        return plan

    records = plan.records
    if spec.has_security:
        securities = _security_map(conn, manifest.id_scheme, (r["security_id"] for r in records))
        if manifest.kind == "listings":
            identity: dict[str, tuple[str, str]] = {}
            for r in records:
                wanted = (r["currency"], r["asset_class"])
                known = securities.get(r["security_id"])
                if known is not None and (known.currency, known.asset_class) != wanted:
                    plan.errors.append(
                        f"line {r['_line']}: {r['security_id']} is stored as {known.currency}/{known.asset_class}"
                    )
                if identity.setdefault(r["security_id"], wanted) != wanted:
                    plan.errors.append(f"line {r['_line']}: {r['security_id']} currency or asset class differs within the file")
                r["instrument_id"] = known.id if known is not None else None
        else:
            for r in records:
                known = securities.get(r["security_id"])
                if known is None:
                    plan.errors.append(f"line {r['_line']}: unknown security {manifest.id_scheme}:{r['security_id']}; ingest its listing first")
                    continue
                r["instrument_id"] = known.id
                if manifest.kind == "bars" and r["currency"] != known.currency:
                    plan.errors.append(f"line {r['_line']}: bar currency {r['currency']} differs from instrument currency {known.currency}")
        if plan.errors:
            return plan

    if manifest.kind == "calendar":
        by_venue: dict[str, set[date]] = defaultdict(set)
        for r in records:
            by_venue[r["venue"]].add(r["session_date"])
        span = (manifest.coverage_end - manifest.coverage_start).days + 1
        for venue, days in sorted(by_venue.items()):
            if len(days) != span:
                plan.errors.append(f"calendar for {venue} lists {len(days)} of the {span} dates in its coverage")
    if manifest.kind in ("bars", "splits", "suspensions"):
        _validate_against_listings(conn, manifest, records, plan)
    if plan.errors:
        return plan

    # Idempotency: duplicates within the file and against stored revisions.
    # A listing for a security not stored yet compares as ("new", security_id),
    # which never equals a stored instrument id.
    seen: dict[tuple, tuple] = {}
    stored = _existing(conn, spec, manifest.provider, records)
    for r in records:
        instrument = r.get("instrument_id") or ("new", r.get("security_id"))
        values = _value_tuple(spec, {**r, "instrument_id": instrument})
        k = tuple(r[name] for name in spec.key) + (r["revision"],)
        if k in seen:
            if seen[k] != values:
                plan.errors.append(f"line {r['_line']}: conflicts with an earlier row for the same key and revision")
            else:
                plan.unchanged += 1
            r["_duplicate"] = True
            continue
        seen[k] = values
        if k in stored:
            if stored[k] != values:
                plan.errors.append(f"line {r['_line']}: revision {r['revision']} is already stored with different values")
            else:
                plan.unchanged += 1
        else:
            plan.inserts += 1
    return plan


def _validate_against_listings(conn: Connection, manifest: Manifest, records: list[dict], plan: Plan) -> None:
    ids = sorted({r["instrument_id"] for r in records})
    tickers = latest_rows(conn, instrument_tickers, instrument_tickers.c.instrument_id.in_(ids),
                          key=("venue", "ticker", "valid_from"))
    intervals: dict[int, list[tuple[str, date, date | None]]] = defaultdict(list)
    for t in tickers:
        intervals[t.instrument_id].append((t.venue, t.valid_from, t.valid_to))
    if manifest.kind == "splits":
        for r in records:
            if not _covered([(s, e) for _, s, e in intervals[r["instrument_id"]]], r["ex_date"]):
                plan.errors.append(f"line {r['_line']}: split on {r['ex_date']} is outside the instrument's listing")
        return
    if manifest.kind == "suspensions":
        for r in records:
            if not intervals[r["instrument_id"]]:
                plan.errors.append(f"line {r['_line']}: instrument has no listing")
        return

    venues = sorted({venue for spans in intervals.values() for venue, _, _ in spans})
    dates = [r["bar_date"] for r in records]
    calendar = latest_rows(
        conn, trading_days, trading_days.c.venue.in_(venues),
        trading_days.c.session_date.between(min(dates), max(dates)), key=("venue", "session_date"),
    ) if venues else []
    sessions: dict[tuple[str, date], list[bool]] = defaultdict(list)
    for day in calendar:
        sessions[(day.venue, day.session_date)].append(bool(day.is_open))
    suspended: dict[int, list[tuple[date, date | None]]] = defaultdict(list)
    for s in latest_rows(conn, trading_suspensions, trading_suspensions.c.instrument_id.in_(ids),
                         key=("instrument_id", "start_date")):
        suspended[s.instrument_id].append((s.start_date, s.end_date))
    for r in records:
        day = r["bar_date"]
        listed = [venue for venue, s, e in intervals[r["instrument_id"]] if _covered([(s, e)], day)]
        if not listed:
            plan.errors.append(f"line {r['_line']}: {r['security_id']} is not listed on {day}")
            continue
        for venue in sorted(set(listed)):
            flags = sessions.get((venue, day))
            if not flags:
                plan.errors.append(f"line {r['_line']}: no {venue} calendar for {day}; ingest the calendar first")
            elif not all(flags):
                plan.errors.append(f"line {r['_line']}: {venue} was closed on {day}")
        if _covered(suspended[r["instrument_id"]], day):
            plan.errors.append(f"line {r['_line']}: {r['security_id']} was suspended on {day}")


# --- writing ------------------------------------------------------------------------


@contextmanager
def writer_lock(engine: Engine) -> Iterator[None]:
    """One ingestion or promotion at a time. PostgreSQL holds a session advisory
    lock on its own connection; SQLite (development only) relies on BEGIN IMMEDIATE
    in each write transaction."""
    if engine.dialect.name != "postgresql":
        yield
        return
    with engine.connect() as lock_conn:
        lock_conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": WRITER_LOCK_KEY})
        lock_conn.commit()
        try:
            yield
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": WRITER_LOCK_KEY})
            lock_conn.commit()


@contextmanager
def _write(engine: Engine) -> Iterator[Connection]:
    with engine.begin() as conn:
        if conn.dialect.name == "sqlite" and not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        yield conn


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class IngestResult:
    status: str  # committed | already-committed | rejected | check-only
    batch_id: int | None = None
    inserted: int = 0
    unchanged: int = 0
    errors: list[str] = field(default_factory=list)


def _manifest_row(manifest: Manifest) -> dict[str, Any]:
    return {
        "provider": manifest.provider, "dataset": manifest.dataset, "kind": manifest.kind,
        "file_name": manifest.file, "sha256": manifest.sha256, "row_count": manifest.row_count,
        "coverage_start": manifest.coverage_start, "coverage_end": manifest.coverage_end,
        "retrieved_at": manifest.retrieved_at, "license_ref": manifest.license_ref,
    }


def _check_daily(conn: Connection, manifest: Manifest) -> None:
    last_end = conn.execute(
        select(func.max(source_manifests.c.coverage_end))
        .join(ingest_batches, ingest_batches.c.manifest_id == source_manifests.c.id)
        .where(
            source_manifests.c.provider == manifest.provider,
            source_manifests.c.dataset == manifest.dataset,
            source_manifests.c.kind == manifest.kind,
            ingest_batches.c.status == "committed",
        )
    ).scalar_one()
    if last_end is None:
        raise IngestionError(f"daily mode needs a committed backfill of {manifest.provider}/{manifest.dataset}/{manifest.kind} first")
    if manifest.coverage_start > last_end + timedelta(days=1):
        raise IngestionError(f"daily file starts {manifest.coverage_start}, leaving a gap after {last_end}")
    if manifest.coverage_end <= last_end:
        raise IngestionError(f"daily file ends {manifest.coverage_end}, not after the committed coverage end {last_end}")


def _open_batch(engine: Engine, manifest: Manifest, mode: str) -> tuple[int, str, int]:
    """Find or create the manifest's batch. Returns (batch id, status, next_row)."""
    with _write(engine) as conn:
        stored = conn.execute(
            select(source_manifests).where(
                source_manifests.c.provider == manifest.provider, source_manifests.c.sha256 == manifest.sha256
            )
        ).first()
        if stored is not None:
            expected = _manifest_row(manifest)
            differs = [name for name, value in expected.items()
                       if (_utc(getattr(stored, name)) if name == "retrieved_at" else getattr(stored, name)) != value]
            if differs:
                raise IngestionError(f"this file was registered with a different manifest ({', '.join(differs)})")
            batch = conn.execute(select(ingest_batches).where(ingest_batches.c.manifest_id == stored.id)).one()
            if batch.status == "committed":
                return batch.id, "committed", batch.next_row
            conn.execute(
                update(ingest_batches).where(ingest_batches.c.id == batch.id)
                .values(status="running", attempts=batch.attempts + 1, error=None, finished_at=None)
            )
            return batch.id, "running", batch.next_row
        if mode == "daily":
            _check_daily(conn, manifest)
        manifest_id = conn.execute(insert(source_manifests).values(**_manifest_row(manifest))).inserted_primary_key[0]
        batch_id = conn.execute(
            insert(ingest_batches).values(
                manifest_id=manifest_id, mode=mode, status="running", rows_total=manifest.row_count
            )
        ).inserted_primary_key[0]
        return batch_id, "running", 0


def _reject(engine: Engine, batch_id: int, errors: list[str]) -> None:
    shown = errors[:MAX_ERRORS_RECORDED]
    if len(errors) > len(shown):
        shown.append(f"... and {len(errors) - len(shown)} more")
    with _write(engine) as conn:
        conn.execute(
            update(ingest_batches).where(ingest_batches.c.id == batch_id)
            .values(status="rejected", error="\n".join(shown), finished_at=_now())
        )


def _ensure_instrument(conn: Connection, manifest: Manifest, record: dict[str, Any]) -> int:
    found = _security_map(conn, manifest.id_scheme, [record["security_id"]]).get(record["security_id"])
    if found is not None:
        return found.id
    instrument_id = conn.execute(
        insert(instruments).values(asset_class=record["asset_class"], currency=record["currency"])
    ).inserted_primary_key[0]
    conn.execute(insert(instrument_identifiers).values(
        instrument_id=instrument_id, scheme=manifest.id_scheme, value=record["security_id"]
    ))
    return instrument_id


def _write_chunk(conn: Connection, manifest: Manifest, records: list[dict[str, Any]]) -> tuple[int, int]:
    spec = KINDS[manifest.kind]
    if manifest.kind == "listings":
        for r in records:
            r["instrument_id"] = _ensure_instrument(conn, manifest, r)
    stored = _existing(conn, spec, manifest.provider, records)
    inserted = unchanged = 0
    for r in records:
        k = tuple(r[name] for name in spec.key) + (r["revision"],)
        values = _value_tuple(spec, r)
        if k in stored:
            if stored[k] != values:
                raise ConflictError(f"line {r['_line']}: revision {r['revision']} is already stored with different values")
            unchanged += 1
            continue
        row = {name: r[name] for name in spec.key + spec.values}
        row.update(provider=manifest.provider, revision=r["revision"], available_at=r["available_at"])
        conn.execute(insert(spec.table).values(**row))
        stored[k] = values
        inserted += 1
    return inserted, unchanged


def ingest(
    engine: Engine,
    manifest_path: str | Path,
    *,
    mode: str = "backfill",
    apply: bool = False,
    chunk_size: int = 500,
    on_chunk: Callable[[int, int], None] | None = None,
) -> IngestResult:
    """Validate a source file and, with apply, write it as one resumable batch.

    on_chunk(batch_id, next_row) runs after each chunk commits (tests use it to
    interrupt a batch)."""
    if mode not in BATCH_MODES:
        raise IngestionError(f"mode must be one of {BATCH_MODES}")
    if chunk_size < 1:
        raise IngestionError("chunk_size must be positive")
    manifest = load_manifest(manifest_path)
    raw_rows = read_rows(manifest)

    if not apply:
        with engine.connect() as conn:
            if mode == "daily":
                _check_daily(conn, manifest)
            plan = plan_batch(conn, manifest, raw_rows)
        status = "rejected" if plan.errors else "check-only"
        return IngestResult(status, None, plan.inserts, plan.unchanged, plan.errors)

    with writer_lock(engine):
        batch_id, status, next_row = _open_batch(engine, manifest, mode)
        if status == "committed":
            return IngestResult("already-committed", batch_id)
        with engine.connect() as conn:
            plan = plan_batch(conn, manifest, raw_rows)
        if plan.errors:
            _reject(engine, batch_id, plan.errors)
            return IngestResult("rejected", batch_id, errors=plan.errors)

        records = plan.records
        try:
            while next_row < len(records):
                chunk = [r for r in records[next_row:next_row + chunk_size] if not r.get("_duplicate")]
                end = min(next_row + chunk_size, len(records))
                skipped = (end - next_row) - len(chunk)
                with _write(engine) as conn:
                    current = conn.execute(
                        select(ingest_batches.c.next_row, ingest_batches.c.status).where(ingest_batches.c.id == batch_id)
                    ).one()
                    if current.status != "running" or current.next_row != next_row:
                        raise IngestionError(f"batch {batch_id} moved under this run (cursor {current.next_row}); rerun to resume")
                    inserted, unchanged = _write_chunk(conn, manifest, chunk)
                    conn.execute(
                        update(ingest_batches).where(ingest_batches.c.id == batch_id).values(
                            next_row=end,
                            inserted=ingest_batches.c.inserted + inserted,
                            unchanged=ingest_batches.c.unchanged + unchanged + skipped,
                        )
                    )
                next_row = end
                if on_chunk is not None:
                    on_chunk(batch_id, next_row)
        except ConflictError as exc:
            _reject(engine, batch_id, [str(exc)])
            return IngestResult("rejected", batch_id, errors=[str(exc)])

        with _write(engine) as conn:
            conn.execute(
                update(ingest_batches).where(ingest_batches.c.id == batch_id)
                .values(status="committed", finished_at=_now())
            )
            final = conn.execute(select(ingest_batches).where(ingest_batches.c.id == batch_id)).one()
        return IngestResult("committed", batch_id, final.inserted, final.unchanged)


# --- coverage verification -------------------------------------------------------------


@dataclass(frozen=True)
class ProviderRange:
    provider: str
    start: date
    end: date | None  # exclusive

    def covers(self, day: date) -> bool:
        return self.start <= day and (self.end is None or day < self.end)


@dataclass(frozen=True)
class CoverageSpec:
    market: str
    currency: str
    start: date
    end: date  # inclusive
    venues: tuple[str, ...]
    calendars: dict[str, str]  # venue -> calendar provider
    asset_classes: tuple[str, ...]
    id_scheme: str
    listing_provider: str
    prices: tuple[ProviderRange, ...]
    bar_availability_hours: int
    benchmark: dict[str, Any]
    fx: dict[str, Any] | None
    benchmark_fallback: str | None
    raw: dict[str, Any]


def _ranges(raw: Any, label: str) -> tuple[ProviderRange, ...]:
    if not isinstance(raw, list) or not raw:
        raise IngestionError(f"{label} must be a non-empty list of provider ranges")
    out = []
    for item in raw:
        try:
            out.append(ProviderRange(
                item["provider"], _parse_date(item["from"], f"{label}.from"),
                _parse_date(item["to"], f"{label}.to") if item.get("to") else None,
            ))
        except (KeyError, TypeError, ValueError) as exc:
            raise IngestionError(f"{label}: {exc}") from None
    out.sort(key=lambda r: r.start)
    for earlier, later in zip(out, out[1:]):
        if earlier.end is None or earlier.end > later.start:
            raise IngestionError(f"{label} ranges overlap at {later.start}")
    return tuple(out)


def _required_int(raw: dict, name: str, label: str) -> int:
    value = raw.get(name)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise IngestionError(f"{label}.{name} is required and must be a non-negative integer")
    return value


def parse_spec(raw: dict[str, Any]) -> CoverageSpec:
    """Validate a coverage spec. FX schedule, carry and availability rules have no defaults."""
    try:
        start = _parse_date(raw["start"], "start")
        end = _parse_date(raw["end"], "end")
        venues = tuple(raw["venues"])
        calendars = dict(raw["calendars"])
        benchmark = dict(raw["benchmark"])
        currency = _currency(raw["currency"], "currency")
        market = _text(raw["market"], "market", 16)
        id_scheme = _text(raw["id_scheme"], "id_scheme", 16)
        listing_provider = _text(raw["listing_provider"], "listing_provider", 32)
        asset_classes = tuple(raw["asset_classes"])
    except (KeyError, TypeError, ValueError) as exc:
        raise IngestionError(f"coverage spec: {exc}") from None
    if end < start:
        raise IngestionError("coverage spec ends before it starts")
    if not venues or not asset_classes:
        raise IngestionError("coverage spec needs venues and asset_classes")
    for name in ("security_id", "provider", "venue"):
        if not isinstance(benchmark.get(name), str) or not benchmark[name]:
            raise IngestionError(f"benchmark.{name} is required")
    _required_int(benchmark, "max_carry_days", "benchmark")
    missing_calendars = [v for v in set(venues) | {benchmark["venue"]} if not calendars.get(v)]
    if missing_calendars:
        raise IngestionError(f"calendars has no provider for {sorted(missing_calendars)}")
    fx = raw.get("fx", "missing")
    if fx == "missing":
        raise IngestionError("coverage spec must state fx (null when no conversion is needed)")
    if fx is not None:
        try:
            _currency(fx["base"], "fx.base")
            _currency(fx["quote"], "fx.quote")
        except (KeyError, TypeError, ValueError) as exc:
            raise IngestionError(f"fx: {exc}") from None
        _ranges(fx.get("schedule"), "fx.schedule")
        _required_int(fx, "max_carry_days", "fx")
        _required_int(fx, "availability_hours", "fx")
        if currency not in (fx["base"], fx["quote"]):
            raise IngestionError(f"fx pair {fx['base']}/{fx['quote']} does not include the game currency {currency}")
    fallback = raw.get("benchmark_fallback")
    if fallback not in (None, "usd_labeled"):
        raise IngestionError("benchmark_fallback must be null or 'usd_labeled'")
    return CoverageSpec(
        market, currency, start, end, venues, calendars, asset_classes, id_scheme, listing_provider,
        _ranges(raw.get("prices"), "prices"), _required_int(raw, "bar_availability_hours", "spec"),
        benchmark, fx, fallback, raw,
    )


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def current_pins(conn: Connection) -> dict[str, int]:
    return {name: conn.execute(select(func.coalesce(func.max(t.c.id), 0))).scalar_one()
            for name, t in PINNED_TABLES.items()}


def _cutoff(day: date, hours: int) -> datetime:
    return datetime.combine(day, datetime.min.time(), timezone.utc) + timedelta(hours=hours)


def _known_by(row, cutoff: datetime) -> bool:
    return _utc(row.available_at) <= cutoff


def verify_coverage(conn: Connection, spec: CoverageSpec, pins: dict[str, int] | None = None) -> dict[str, Any]:
    """Check every date of the spec range against data at or below the pins."""
    pins = pins or current_pins(conn)
    carry = max(spec.benchmark["max_carry_days"], (spec.fx or {}).get("max_carry_days", 0))
    lo, hi = spec.start - timedelta(days=carry), spec.end
    issues: list[dict[str, str]] = []
    spec_problems: list[str] = []

    def issue(day: date, code: str, detail: str = "") -> None:
        issues.append({"date": day.isoformat(), "code": code, "detail": detail})

    # Calendars per venue (latest revision from the named provider).
    venues = sorted(set(spec.venues) | {spec.benchmark["venue"]})
    open_days: dict[str, dict[date, bool]] = {}
    for venue in venues:
        rows = latest_rows(
            conn, trading_days, trading_days.c.venue == venue, trading_days.c.provider == spec.calendars[venue],
            trading_days.c.session_date.between(lo, hi), key=("venue", "session_date"), pin=pins["trading_days"],
        )
        open_days[venue] = {r.session_date: bool(r.is_open) for r in rows}

    # Point-in-time universe from the listing provider's ticker intervals.
    tickers = latest_rows(
        conn, instrument_tickers, instrument_tickers.c.provider == spec.listing_provider,
        instrument_tickers.c.venue.in_(spec.venues), key=("venue", "ticker", "valid_from"),
        pin=pins["instrument_tickers"],
    )
    eligible = {
        row.id for row in conn.execute(select(instruments.c.id).where(instruments.c.asset_class.in_(spec.asset_classes)))
    }
    tickers = [t for t in tickers if t.instrument_id in eligible]
    ids = sorted({t.instrument_id for t in tickers})
    currencies = {
        row.id: row.currency for row in conn.execute(select(instruments.c.id, instruments.c.currency).where(instruments.c.id.in_(ids)))
    } if ids else {}
    labels = {
        row.instrument_id: row.value for row in conn.execute(
            select(instrument_identifiers.c.instrument_id, instrument_identifiers.c.value)
            .where(instrument_identifiers.c.scheme == spec.id_scheme, instrument_identifiers.c.instrument_id.in_(ids))
        )
    } if ids else {}
    suspended: dict[int, list[tuple[date, date | None]]] = defaultdict(list)
    if ids:
        for s in latest_rows(conn, trading_suspensions, trading_suspensions.c.instrument_id.in_(ids),
                             key=("instrument_id", "start_date"), pin=pins["trading_suspensions"]):
            suspended[s.instrument_id].append((s.start_date, s.end_date))

    benchmark = _security_map(conn, spec.id_scheme, [spec.benchmark["security_id"]]).get(spec.benchmark["security_id"])
    if benchmark is None:
        spec_problems.append(f"benchmark {spec.id_scheme}:{spec.benchmark['security_id']} is not stored")

    foreign = {currencies[i] for i in ids} - {spec.currency}
    benchmark_foreign = benchmark is not None and benchmark.currency != spec.currency
    if foreign and spec.fx is None:
        spec_problems.append(f"instruments trade in {sorted(foreign)} but the spec has no fx rule")
    if benchmark_foreign and spec.fx is None and spec.benchmark_fallback != "usd_labeled":
        spec_problems.append("the benchmark needs fx or benchmark_fallback 'usd_labeled'")
    if spec.fx is not None:
        pair = {spec.fx["base"], spec.fx["quote"]}
        needed = foreign | ({benchmark.currency} if benchmark_foreign else set())
        if not needed <= pair:
            spec_problems.append(f"fx pair {sorted(pair)} cannot convert {sorted(needed)}")

    # Every revision at or below the pins, newest first: a day passes when some
    # revision was known by its cutoff, the same rule window_close reads with.
    bar_ids = ids + ([benchmark.id] if benchmark is not None else [])
    bars: dict[tuple[int, date, str], list[Any]] = defaultdict(list)
    providers = sorted({r.provider for r in spec.prices} | {spec.benchmark["provider"]})
    if bar_ids:
        for b in conn.execute(select(price_bars).where(
            price_bars.c.instrument_id.in_(bar_ids), price_bars.c.provider.in_(providers),
            price_bars.c.bar_date.between(lo, hi), price_bars.c.id <= pins["price_bars"],
        ).order_by(price_bars.c.revision.desc())):
            bars[(b.instrument_id, b.bar_date, b.provider)].append(b)

    fx_rows: dict[tuple[date, str], list[Any]] = defaultdict(list)
    fx_schedule = _ranges(spec.fx["schedule"], "fx.schedule") if spec.fx else ()
    if spec.fx is not None:
        for r in conn.execute(select(fx_rates).where(
            fx_rates.c.base_currency == spec.fx["base"], fx_rates.c.quote_currency == spec.fx["quote"],
            fx_rates.c.rate_date.between(lo, hi), fx_rates.c.id <= pins["fx_rates"],
        ).order_by(fx_rates.c.revision.desc())):
            fx_rows[(r.rate_date, r.provider)].append(r)

    def known(revisions: list[Any], cutoff: datetime) -> Any:
        return next((row for row in revisions if _known_by(row, cutoff)), None)

    game_days: set[str] = set()
    day = spec.start
    while day <= spec.end:
        missing_calendar = [v for v in venues if day not in open_days[v]]
        if missing_calendar:
            issue(day, "calendar_missing", ",".join(missing_calendar))
            day += timedelta(days=1)
            continue
        open_venues = [v for v in spec.venues if open_days[v][day]]
        if not open_venues:
            day += timedelta(days=1)
            continue
        game_days.add(day.isoformat())
        cutoff = _cutoff(day, spec.bar_availability_hours)
        scheduled = [r for r in spec.prices if r.covers(day)]
        if len(scheduled) != 1:
            issue(day, "price_schedule_gap")
        listed = defaultdict(list)
        for t in tickers:
            if t.venue in open_venues and _covered([(t.valid_from, t.valid_to)], day):
                listed[t.instrument_id].append(t.ticker)
        by_ticker = defaultdict(list)
        for t in tickers:
            if _covered([(t.valid_from, t.valid_to)], day):
                by_ticker[(t.venue, t.ticker)].append(t.instrument_id)
        for (venue, ticker), owners in sorted(by_ticker.items()):
            if len(set(owners)) > 1:
                issue(day, "ticker_ambiguous", f"{venue}:{ticker}")
        if not listed:
            issue(day, "empty_universe")
        for instrument_id, names in sorted(listed.items()):
            label = labels.get(instrument_id, str(instrument_id))
            if len(names) > 1:
                issue(day, "listing_ambiguous", label)
            if _covered(suspended[instrument_id], day) or len(scheduled) != 1:
                continue
            revisions = bars.get((instrument_id, day, scheduled[0].provider), [])
            if not revisions:
                issue(day, "bar_missing", label)
            elif known(revisions, cutoff) is None:
                issue(day, "bar_not_yet_available", label)
        if benchmark is not None:
            # Carry only across benchmark-closed days: the latest open session on or
            # before this day, within the carry limit, must have its own bar.
            bench_days = open_days[spec.benchmark["venue"]]
            session = next(
                (day - timedelta(days=back) for back in range(spec.benchmark["max_carry_days"] + 1)
                 if bench_days.get(day - timedelta(days=back))),
                None,
            )
            if session is None:
                issue(day, "benchmark_missing", "no open session within the carry limit")
            elif known(bars.get((benchmark.id, session, spec.benchmark["provider"]), []), cutoff) is None:
                issue(day, "benchmark_missing", session.isoformat())
        if spec.fx is not None:
            entries = [r for r in fx_schedule if r.covers(day)]
            if len(entries) != 1:
                issue(day, "fx_schedule_gap")
            else:
                entry = entries[0]
                fx_cutoff = _cutoff(day, spec.fx["availability_hours"])
                found = None
                for back in range(spec.fx["max_carry_days"] + 1):
                    rate_day = day - timedelta(days=back)
                    if rate_day < entry.start:
                        break  # never carry a rate across a source cutover
                    found = known(fx_rows.get((rate_day, entry.provider), []), fx_cutoff)
                    if found is not None:
                        break
                if found is None:
                    issue(day, "fx_missing", entry.provider)
        day += timedelta(days=1)

    failing = {i["date"] for i in issues}
    runs: list[list[str]] = []
    day = spec.start
    while day <= spec.end:
        if day.isoformat() not in failing:
            if runs and runs[-1][1] == (day - timedelta(days=1)).isoformat():
                runs[-1][1] = day.isoformat()
            else:
                runs.append([day.isoformat(), day.isoformat()])
        day += timedelta(days=1)
    # Closed days join the runs around them; a run of closed days alone is not playable.
    runs = [run for run in runs if any(run[0] <= d <= run[1] for d in game_days)]
    tail_start = runs[-1][0] if runs and runs[-1][1] == spec.end.isoformat() else None

    report = {
        "spec": spec.raw,
        "pins": pins,
        "game_days": len(game_days),
        "spec_problems": spec_problems,
        "issues": issues,
        "passing_runs": runs,
        "earliest_start_ending_at_end": tail_start,
        "qualified": not spec_problems and not issues and bool(game_days),
    }
    report["sha256"] = hashlib.sha256(_canonical(report).encode()).hexdigest()
    return report


# --- promotion -----------------------------------------------------------------------


def _spec_providers(spec: CoverageSpec) -> set[str]:
    providers = set(spec.calendars.values()) | {spec.listing_provider, spec.benchmark["provider"]}
    providers |= {r.provider for r in spec.prices}
    if spec.fx is not None:
        providers |= {r.provider for r in _ranges(spec.fx["schedule"], "fx.schedule")}
    return providers


def promote(engine: Engine, raw_spec: dict[str, Any], *, report_sha256: str, promoted_by: str) -> dict[str, Any]:
    """Re-verify under the writer lock and record a playable window pinned to the data verified."""
    spec = parse_spec(raw_spec)
    if not promoted_by or len(promoted_by) > 64:
        raise IngestionError("promoted_by must be 1-64 characters")
    with writer_lock(engine):
        with _write(engine) as conn:
            open_batches = conn.execute(
                select(source_manifests.c.provider, ingest_batches.c.id)
                .join(source_manifests, source_manifests.c.id == ingest_batches.c.manifest_id)
                .where(ingest_batches.c.status == "running",
                       source_manifests.c.provider.in_(sorted(_spec_providers(spec))))
            ).all()
            if open_batches:
                raise IngestionError(
                    "unfinished batches for this spec's providers: "
                    + ", ".join(f"{p}#{i}" for p, i in open_batches) + "; resume them first"
                )
            report = verify_coverage(conn, spec)
            if not report["qualified"]:
                raise IngestionError("coverage does not qualify; run verify to see the issues")
            if report["sha256"] != report_sha256:
                raise IngestionError(
                    f"the data changed since review: report is now {report['sha256']}, reviewed {report_sha256}"
                )
            overlap = conn.execute(
                select(playable_windows.c.id).where(
                    playable_windows.c.market == spec.market,
                    playable_windows.c.currency == spec.currency,
                    playable_windows.c.status == "promoted",
                    playable_windows.c.start_date <= spec.end,
                    playable_windows.c.end_date >= spec.start,
                )
            ).first()
            if overlap is not None:
                raise IngestionError(f"window {overlap.id} already covers part of this range; revoke it first")
            window_id = conn.execute(insert(playable_windows).values(
                market=spec.market, currency=spec.currency, start_date=spec.start, end_date=spec.end,
                status="promoted", spec=_canonical(spec.raw), pins=_canonical(report["pins"]),
                report_sha256=report["sha256"], promoted_by=promoted_by,
            )).inserted_primary_key[0]
    return {"window_id": window_id, "report_sha256": report["sha256"], "pins": report["pins"]}


def revoke(engine: Engine, window_id: int) -> None:
    with writer_lock(engine), _write(engine) as conn:
        changed = conn.execute(
            update(playable_windows)
            .where(playable_windows.c.id == window_id, playable_windows.c.status == "promoted")
            .values(status="revoked", revoked_at=_now())
        ).rowcount
        if changed != 1:
            raise IngestionError(f"window {window_id} is not a promoted window")


def window_close(conn: Connection, window_id: int, security_id: str, bar_date: date) -> Decimal | None:
    """The close a promoted window sees for one security and date: the scheduled
    provider's latest revision at or below the window's pins and known by the
    spec's availability cutoff. None when unavailable."""
    window = conn.execute(select(playable_windows).where(playable_windows.c.id == window_id)).one()
    if window.status != "promoted":
        return None
    raw = json.loads(window.spec)
    spec = parse_spec(raw)
    pins = json.loads(window.pins)
    if not spec.start <= bar_date <= spec.end:
        return None
    instrument = _security_map(conn, spec.id_scheme, [security_id]).get(security_id)
    if instrument is None:
        return None
    if security_id == spec.benchmark["security_id"]:
        provider = spec.benchmark["provider"]
    else:
        scheduled = [r for r in spec.prices if r.covers(bar_date)]
        if len(scheduled) != 1:
            return None
        provider = scheduled[0].provider
    rows = latest_rows(
        conn, price_bars, price_bars.c.instrument_id == instrument.id, price_bars.c.bar_date == bar_date,
        price_bars.c.provider == provider, key=("instrument_id", "bar_date"), pin=pins["price_bars"],
        as_of=_cutoff(bar_date, spec.bar_availability_hours),
    )
    return Decimal(str(rows[0].close)) if rows else None


def status(conn: Connection) -> dict[str, Any]:
    batches = conn.execute(
        select(ingest_batches.c.id, ingest_batches.c.status, ingest_batches.c.mode, ingest_batches.c.next_row,
               ingest_batches.c.rows_total, ingest_batches.c.inserted, ingest_batches.c.unchanged,
               source_manifests.c.provider, source_manifests.c.kind, source_manifests.c.file_name)
        .join(source_manifests, source_manifests.c.id == ingest_batches.c.manifest_id)
        .order_by(ingest_batches.c.id)
    ).all()
    windows = conn.execute(select(
        playable_windows.c.id, playable_windows.c.market, playable_windows.c.currency, playable_windows.c.start_date,
        playable_windows.c.end_date, playable_windows.c.status, playable_windows.c.report_sha256,
    ).order_by(playable_windows.c.id)).all()
    return {
        "batches": [dict(row._mapping) for row in batches],
        "windows": [dict(row._mapping) for row in windows],
    }
