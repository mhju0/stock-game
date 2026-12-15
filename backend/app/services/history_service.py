"""Read only the data known inside a historical session's pinned window."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import hmac
import json
import weakref

from fastapi import HTTPException
from sqlalchemy import and_, func, inspect, or_, select
from sqlalchemy.orm import Session

from app.auth import SECRET_KEY
from app.historical_session_models import historical_game_sessions
from app.history_ingestion_models import (
    instrument_identifiers, playable_windows, trading_days, trading_suspensions,
)
from app.history_models import fx_rates, instrument_tickers, instruments, price_bars, split_events
from app.services.history_dataset import CoverageSpec, _cutoff, _latest, _ranges, _utc, latest_rows, parse_spec


# Binds whose historical tables have been seen. Migrations only add these
# tables, so a positive answer holds for the life of the process; a negative
# one is asked again, which lets a migration take effect without a restart.
_schema_seen = weakref.WeakSet()


def schema_seen_once(db: Session, seen, probe) -> bool:
    """Run a schema probe until it first succeeds for this database."""
    bind = db.get_bind()
    if bind in seen:
        return True
    available = probe(inspect(db.connection()))
    if available:
        seen.add(bind)
    return available


def historical_schema_available(db: Session) -> bool:
    return schema_seen_once(db, _schema_seen, lambda inspector: (
        inspector.has_table(historical_game_sessions.name) and inspector.has_table(playable_windows.name)
    ))


def require_historical_schema(db: Session) -> None:
    if not historical_schema_available(db):
        raise HTTPException(status_code=503, detail="Historical game storage is not available")


@dataclass(frozen=True)
class HistoricalMarket:
    db: Session
    session: Mapping
    spec: CoverageSpec
    pins: dict[str, int]
    day: date

    @property
    def blind(self) -> bool:
        return self.session["blind"] and self.session["status"] == "active"

    def label_date(self, day: date) -> date | int:
        return (day - self.session["sim_start"]).days if self.blind else day

    def alias(self, instrument_id: int) -> str:
        identity = f"historical-blind:{self.session['id']}:{instrument_id}".encode()
        return hmac.new(SECRET_KEY.encode(), identity, sha256).hexdigest()[:16].upper()

    def known(self, table, *conditions, key, as_of=None):
        return latest_rows(
            self.db.connection(), table, *conditions, key=key, pin=self.pins[table.name],
            as_of=as_of or _cutoff(self.day, self.spec.bar_availability_hours),
        )

    def universe(self):
        """Instruments tradable on this market's day.

        Loaded once per market: the fields are frozen and every read is
        bounded by the pinned row ids, so the answer cannot change. Callers
        get their own row dicts.
        """
        rows = self.__dict__.get("_universe")
        if rows is None:
            rows = self._load_universe()
            object.__setattr__(self, "_universe", rows)
        return [row.copy() for row in rows]

    def _load_universe(self):
        listings = self.known(
            instrument_tickers,
            instrument_tickers.c.provider == self.spec.listing_provider,
            instrument_tickers.c.venue.in_(self.spec.venues),
            instrument_tickers.c.valid_from <= self.day,
            key=("venue", "ticker", "valid_from"),
        )
        active = [row for row in listings if row.valid_to is None or row.valid_to > self.day]
        assets = self.db.execute(select(instruments).where(
            instruments.c.id.in_({row.instrument_id for row in active}),
            instruments.c.asset_class.in_(self.spec.asset_classes),
        )).mappings()
        currencies = {asset["id"]: asset["currency"] for asset in assets}
        first_listed = {}
        for row in listings:
            key = (row.instrument_id, row.venue)
            first_listed[key] = min(first_listed.get(key, row.valid_from), row.valid_from)

        rows = []
        for row in active:
            if row.instrument_id not in currencies:
                continue
            alias = self.alias(row.instrument_id) if self.blind else None
            rows.append({
                "instrument_id": row.instrument_id,
                "symbol": alias or row.ticker,
                "name": alias or row.name or row.ticker,
                "venue": row.venue,
                "currency": currencies[row.instrument_id],
                "listed_on": first_listed[(row.instrument_id, row.venue)],
            })
        if self.blind:
            by_alias = {row["symbol"]: row for row in rows}
            return sorted(by_alias.values(), key=lambda row: row["symbol"])
        return sorted(rows, key=lambda row: (row["symbol"], row["venue"]))

    def public_asset(self, row: dict) -> dict:
        return {
            "symbol": row["symbol"],
            "name": row["name"],
            "venue": None if self.blind else row["venue"],
            "currency": row["currency"],
            "listed_on": None if self.blind else row["listed_on"],
        }

    def asset(self, symbol: str, venue: str | None = None) -> dict:
        candidates = [
            row for row in self.universe()
            if row["symbol"].casefold() == symbol.casefold() and (not venue or row["venue"] == venue)
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="Historical instrument not found")
        if len(candidates) != 1:
            raise HTTPException(status_code=409, detail="Specify a venue for this symbol")
        return candidates[0]

    def bars(self, instrument_id: int, start: date, *, provider: str | None = None, limit: int = 400):
        bars = price_bars.c
        schedule = [
            and_(bars.provider == entry.provider, bars.bar_date >= entry.start,
                 bars.bar_date < entry.end if entry.end is not None else True)
            for entry in self.spec.prices
        ]
        ranked = select(
            price_bars,
            func.row_number().over(
                partition_by=bars.bar_date, order_by=bars.revision.desc()
            ).label("position"),
        ).where(
            bars.instrument_id == instrument_id, bars.bar_date.between(start, self.day),
            bars.id <= self.pins["price_bars"],
            bars.available_at <= _cutoff(self.day, self.spec.bar_availability_hours),
            bars.provider == provider if provider else or_(*schedule),
        ).subquery()
        newest_first = self.db.execute(select(ranked).where(ranked.c.position == 1)
                                       .order_by(ranked.c.bar_date.desc()).limit(limit)).all()
        return list(reversed(newest_first))

    def splits(self, instrument_ids, after, through):
        hours = self.spec.bar_availability_hours
        rows = self.db.execute(select(split_events).where(
            split_events.c.instrument_id.in_(list(instrument_ids)),
            split_events.c.ex_date > after, split_events.c.ex_date <= through,
            split_events.c.id <= self.pins["split_events"],
            split_events.c.available_at <= _cutoff(through, hours),
        ))
        known = _latest((row for row in rows if _utc(row.available_at) <= _cutoff(row.ex_date, hours)
                         and any(entry.provider == row.provider and entry.covers(row.ex_date)
                                 for entry in self.spec.prices)),
                        lambda row: (row.instrument_id, row.ex_date))
        return sorted(known.values(), key=lambda row: row.ex_date)

    def quotes(self, assets):
        if not assets:
            return {}
        first = self.day - timedelta(days=10)
        rows = self.known(
            price_bars, price_bars.c.instrument_id.in_({asset["instrument_id"] for asset in assets}),
            price_bars.c.bar_date.between(first, self.day),
            price_bars.c.provider.in_({entry.provider for entry in self.spec.prices}),
            key=("instrument_id", "bar_date"),
        )
        closes = {}
        for row in sorted(rows, key=lambda row: row.bar_date):
            if any(entry.provider == row.provider and entry.covers(row.bar_date) for entry in self.spec.prices):
                points = closes.setdefault(row.instrument_id, [])
                points.append(row)
        actions = {}
        for row in self.splits(closes, first, self.day):
            actions.setdefault(row.instrument_id, []).append(row)
        result = {}
        for asset in assets:
            points = closes.get(asset["instrument_id"], ())
            if not points:
                continue
            current = points[-1]
            change = None
            if len(points) >= 2 and current.bar_date == self.day:
                previous = points[-2]
                factor = Decimal(1)
                for split in actions.get(asset["instrument_id"], ()):
                    if previous.bar_date < split.ex_date <= current.bar_date:
                        factor *= Decimal(split.numerator) / split.denominator
                change = float(current.close * factor / previous.close - 1)
            result[asset["instrument_id"]] = {"close": current.close, "change": change}
        return result

    def benchmark_bars(self, start: date, *, limit: int = 400):
        identifier = self.spec.benchmark["security_id"]
        instrument_id = self.db.execute(select(instrument_identifiers.c.instrument_id).where(
            instrument_identifiers.c.scheme == self.spec.id_scheme,
            instrument_identifiers.c.value == identifier,
        )).scalar_one_or_none()
        if instrument_id is None:
            return []
        return self.bars(instrument_id, start, provider=self.spec.benchmark["provider"], limit=limit)

    def benchmark_close(self):
        venue = self.spec.benchmark["venue"]
        floor = self.day - timedelta(days=self.spec.benchmark["max_carry_days"])
        sessions = self.known(
            trading_days, trading_days.c.venue == venue,
            trading_days.c.provider == self.spec.calendars[venue],
            trading_days.c.session_date.between(floor, self.day),
            key=("venue", "session_date"),
        )
        relevant_day = max((row.session_date for row in sessions if row.is_open), default=None)
        if relevant_day is None:
            return None
        bars = self.benchmark_bars(relevant_day, limit=1)
        return next((row for row in bars if row.bar_date == relevant_day), None)

    def rate(self, *, fill_at=None):
        fx = self.spec.fx
        if fx is None:
            return None
        entry = next((item for item in _ranges(fx["schedule"], "fx.schedule") if item.covers(self.day)), None)
        if entry is None:
            return None
        earliest = max(entry.start, self.day - timedelta(days=fx["max_carry_days"]))
        cutoff = _cutoff(self.day, fx["availability_hours"])
        if fill_at is not None:
            cutoff = min(cutoff, fill_at)
        rates = self.known(
            fx_rates, fx_rates.c.base_currency == fx["base"], fx_rates.c.quote_currency == fx["quote"],
            fx_rates.c.provider == entry.provider, fx_rates.c.rate_date.between(earliest, self.day),
            key=("base_currency", "quote_currency", "rate_date"), as_of=cutoff,
        )
        return max(rates, key=lambda row: row.rate_date, default=None)

    def is_open(self, venue: str) -> bool:
        if venue not in self.spec.calendars:
            return False
        rows = self.known(
            trading_days, trading_days.c.venue == venue,
            trading_days.c.provider == self.spec.calendars[venue],
            trading_days.c.session_date == self.day,
            key=("venue", "session_date"),
        )
        return bool(rows and rows[0].is_open)

    def suspended(self, instrument_id: int) -> bool:
        rows = self.known(
            trading_suspensions, trading_suspensions.c.instrument_id == instrument_id,
            trading_suspensions.c.start_date <= self.day, key=("instrument_id", "start_date"),
        )
        return any(row.end_date is None or self.day < row.end_date for row in rows)


def historical_market(
    db: Session, session: Mapping, requested_end: date | None = None, *, future: bool = False,
) -> HistoricalMarket:
    window = db.execute(select(playable_windows).where(
        playable_windows.c.id == session["dataset_version"],
        playable_windows.c.status == "promoted",
    )).mappings().first()
    if window is None:
        raise HTTPException(status_code=409, detail="Historical dataset is unavailable")
    if future and (not session["god_mode"] or not session["god_used"] or session["blind"]
                   or session["status"] != "active"):
        raise HTTPException(status_code=403, detail="God Mode is required for future history")
    if session["blind"] and session["status"] == "active" and requested_end is not None:
        raise HTTPException(status_code=422, detail="Date filters are unavailable in Blind Mode")
    ceiling = min(window["end_date"], session["sim_end"]) if future else session["sim_date"]
    day = min(requested_end, ceiling) if requested_end else ceiling
    if day < window["start_date"]:
        raise HTTPException(status_code=422, detail="Date is outside the historical dataset")
    return HistoricalMarket(db, session, parse_spec(json.loads(window["spec"])), json.loads(window["pins"]), day)
