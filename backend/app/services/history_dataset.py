"""Shared dataset validation and point-in-time query primitives."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re
from typing import Any, Callable, Iterable

from sqlalchemy import select
from sqlalchemy.engine import Connection

CURRENCY = re.compile(r"^[A-Z]{3}$")


class IngestionError(Exception):
    """A problem the operator must fix; nothing further was written."""



def _utc(value: datetime) -> datetime:
    """Aware UTC; naive values (SQLite reads) are taken as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)



def _parse_date(raw: str, label: str) -> date:
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{label} is not an ISO date: {raw!r}") from None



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



def _cutoff(day: date, hours: int) -> datetime:
    return datetime.combine(day, datetime.min.time(), timezone.utc) + timedelta(hours=hours)



def _known_by(row, cutoff: datetime) -> bool:
    return _utc(row.available_at) <= cutoff
