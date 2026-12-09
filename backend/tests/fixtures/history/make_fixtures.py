"""Builds the synthetic history fixtures in this directory. Run from backend/:

    venv/bin/python tests/fixtures/history/make_fixtures.py

Every value is invented. The scenario borrows the shape of the 1997 Korean
crisis window (Saturday KRX sessions, a December sell-off, a USD/KRW spike)
so the ingestion path sees realistic structure without any licensed data:

- KRX calendar: open Monday-Saturday, closed Sundays, 1997-12-25 and 1997-12-31.
- US-INDEX calendar: open Monday-Friday, closed 1997-11-27 and 1997-12-25.
- F0001 listed throughout, with a 2-for-1 split on 1997-12-22.
- F0002 delisted: a second listing revision, known 1997-12-10, ends it on 1997-12-15.
- F0003 lists (IPO) on 1997-11-17.
- F0004 is suspended from 1997-12-01 until 1997-12-08 (no bars then).
- SPX, an index on US-INDEX, is the benchmark; H.10-style USD/KRW on US business days.

test_history_ingestion.py checks that rerunning this script reproduces the files.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
RETRIEVED_AT = "2026-12-01T00:00:00Z"
START, END = date(1997, 10, 27), date(1997, 12, 31)
KRX_CLOSED = {date(1997, 12, 25), date(1997, 12, 31)}
US_CLOSED = {date(1997, 11, 27), date(1997, 12, 25)}

COLUMNS = {
    "listings": ["security_id", "venue", "ticker", "name", "currency", "asset_class", "valid_from", "valid_to",
                 "revision", "available_at"],
    "calendar": ["venue", "session_date", "is_open", "revision", "available_at"],
    "bars": ["security_id", "bar_date", "currency", "open", "high", "low", "close", "volume", "revision",
             "available_at"],
    "fx": ["base_currency", "quote_currency", "rate_date", "rate", "revision", "available_at"],
    "suspensions": ["security_id", "start_date", "end_date", "reason", "revision", "available_at"],
    "splits": ["security_id", "ex_date", "numerator", "denominator", "revision", "available_at"],
}


def write_source(
    directory: Path,
    name: str,
    kind: str,
    provider: str,
    rows: list[dict],
    coverage: tuple[date, date],
    *,
    dataset: str = "fixture",
    id_scheme: str | None = "fixture",
    retrieved_at: str = RETRIEVED_AT,
) -> Path:
    """Write NAME.csv and NAME.manifest.json; returns the manifest path."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS[kind], lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({key: "" if row.get(key) is None else row[key] for key in COLUMNS[kind]})
    data = buffer.getvalue().encode("utf-8")
    (directory / f"{name}.csv").write_bytes(data)
    manifest = {
        "provider": provider,
        "dataset": dataset,
        "kind": kind,
        "file": f"{name}.csv",
        "sha256": hashlib.sha256(data).hexdigest(),
        "row_count": len(rows),
        "coverage": {"start": coverage[0].isoformat(), "end": coverage[1].isoformat()},
        "retrieved_at": retrieved_at,
        "license_ref": "synthetic-fixture",
    }
    if id_scheme is not None:
        manifest["id_scheme"] = id_scheme
    path = directory / f"{name}.manifest.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def days(start: date = START, end: date = END):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def krx_open(day: date) -> bool:
    return day.weekday() != 6 and day not in KRX_CLOSED


def us_open(day: date) -> bool:
    return day.weekday() < 5 and day not in US_CLOSED


def calendar_rows(venue: str, is_open, start: date = START, end: date = END) -> list[dict]:
    return [
        {"venue": venue, "session_date": d.isoformat(), "is_open": "true" if is_open(d) else "false",
         "revision": 1, "available_at": "1997-01-02T00:00:00Z"}
        for d in days(start, end)
    ]


def listing_rows() -> list[dict]:
    def row(security, ticker, name, valid_from, valid_to=None, revision=1, available_at=None, venue="KRX",
            currency="KRW", asset_class="equity"):
        return {"security_id": security, "venue": venue, "ticker": ticker, "name": name, "currency": currency,
                "asset_class": asset_class, "valid_from": valid_from, "valid_to": valid_to, "revision": revision,
                "available_at": available_at or f"{valid_from}T00:00:00Z"}

    return [
        row("F0001", "000001", "Fixture Electronics", "1975-06-11"),
        row("F0002", "000002", "Fixture Steel", "1990-01-03"),
        row("F0002", "000002", "Fixture Steel", "1990-01-03", valid_to="1997-12-15", revision=2,
            available_at="1997-12-10T09:00:00Z"),
        row("F0003", "000003", "Fixture Telecom", "1997-11-17", available_at="1997-11-10T00:00:00Z"),
        row("F0004", "000004", "Fixture Construction", "1988-05-02"),
    ]


def benchmark_listing_rows() -> list[dict]:
    return [{"security_id": "SPX", "venue": "US-INDEX", "ticker": "SPX", "name": "Fixture S&P 500",
             "currency": "USD", "asset_class": "index", "valid_from": "1957-03-04", "valid_to": None,
             "revision": 1, "available_at": "1957-03-04T00:00:00Z"}]


def _price(base: Decimal, index: int, crash_from: int) -> Decimal:
    wiggle = Decimal((index * 37) % 11 - 5) / Decimal(100)
    drift = Decimal(-3) / Decimal(100) * max(0, index - crash_from)
    return (base * (Decimal(1) + wiggle + drift)).quantize(Decimal(1))


def kr_bar_rows() -> list[dict]:
    listed = {
        "F0001": (date(1975, 6, 11), None, Decimal(60000)),
        "F0002": (date(1990, 1, 3), date(1997, 12, 15), Decimal(42000)),
        "F0003": (date(1997, 11, 17), None, Decimal(15000)),
        "F0004": (date(1988, 5, 2), None, Decimal(8000)),
    }
    suspended = (date(1997, 12, 1), date(1997, 12, 8))
    rows = []
    for index, day in enumerate(d for d in days() if krx_open(d)):
        for security, (start, end, base) in listed.items():
            if day < start or (end is not None and day >= end):
                continue
            if security == "F0004" and suspended[0] <= day < suspended[1]:
                continue
            close = _price(base, index, crash_from=30)
            if security == "F0001" and day >= date(1997, 12, 22):
                close = (close / 2).quantize(Decimal(1))
            rows.append({"security_id": security, "bar_date": day.isoformat(), "currency": "KRW",
                         "open": close, "high": close + 100, "low": close - 100, "close": close,
                         "volume": 1000 + index, "revision": 1, "available_at": f"{day.isoformat()}T06:30:00Z"})
    return rows


def spx_bar_rows() -> list[dict]:
    rows = []
    for index, day in enumerate(d for d in days() if us_open(d)):
        close = Decimal("940.00") + Decimal((index * 13) % 17) - Decimal(8)
        rows.append({"security_id": "SPX", "bar_date": day.isoformat(), "currency": "USD", "open": None,
                     "high": None, "low": None, "close": f"{close:.2f}", "volume": None, "revision": 1,
                     "available_at": f"{day.isoformat()}T21:00:00Z"})
    return rows


def fx_rows(start: date = START, end: date = END) -> list[dict]:
    rows = []
    for index, day in enumerate(d for d in days(start, end) if us_open(d)):
        rate = Decimal("965.0") + Decimal(index) * Decimal("17.5")
        rows.append({"base_currency": "USD", "quote_currency": "KRW", "rate_date": day.isoformat(),
                     "rate": f"{rate:.4f}", "revision": 1,
                     "available_at": f"{(day + timedelta(days=1)).isoformat()}T17:00:00Z"})
    return rows


def spec() -> dict:
    return {
        "market": "KR",
        "currency": "KRW",
        "start": "1997-11-03",
        "end": "1997-12-31",
        "venues": ["KRX"],
        "calendars": {"KRX": "fixture-krx", "US-INDEX": "fixture-us"},
        "asset_classes": ["equity"],
        "id_scheme": "fixture",
        "listing_provider": "fixture-krx",
        "prices": [{"provider": "fixture-krx", "from": "1956-03-03", "to": None}],
        "bar_availability_hours": 24,
        "benchmark": {"security_id": "SPX", "provider": "fixture-us", "venue": "US-INDEX", "max_carry_days": 4},
        "fx": {"base": "USD", "quote": "KRW",
               "schedule": [{"provider": "fixture-h10", "from": "1981-04-13", "to": "2003-12-01"}],
               "max_carry_days": 4, "availability_hours": 48},
        "benchmark_fallback": None,
    }


# Ingestion order: listings and calendars before bars, suspensions before bars.
SOURCES = [
    ("krx-listings", "listings", "fixture-krx", listing_rows, (START, END), "kr-equity"),
    ("us-index-listings", "listings", "fixture-us", benchmark_listing_rows, (START, END), "us-index"),
    ("krx-calendar", "calendar", "fixture-krx", lambda: calendar_rows("KRX", krx_open), (START, END), "kr-equity"),
    ("us-index-calendar", "calendar", "fixture-us", lambda: calendar_rows("US-INDEX", us_open), (START, END), "us-index"),
    ("krx-suspensions", "suspensions", "fixture-krx",
     lambda: [{"security_id": "F0004", "start_date": "1997-12-01", "end_date": "1997-12-08",
               "reason": "fixture suspension", "revision": 1, "available_at": "1997-12-01T00:00:00Z"}],
     (START, END), "kr-equity"),
    ("krx-splits", "splits", "fixture-krx",
     lambda: [{"security_id": "F0001", "ex_date": "1997-12-22", "numerator": 2, "denominator": 1,
               "revision": 1, "available_at": "1997-12-01T00:00:00Z"}],
     (START, END), "kr-equity"),
    ("krx-bars", "bars", "fixture-krx", kr_bar_rows, (START, END), "kr-equity"),
    ("us-index-bars", "bars", "fixture-us", spx_bar_rows, (START, END), "us-index"),
    ("h10-usdkrw", "fx", "fixture-h10", fx_rows, (START, END), "usd-krw"),
]

MANIFESTS = [f"{name}.manifest.json" for name, *_ in SOURCES]


def build(directory: Path = HERE) -> list[Path]:
    paths = []
    for name, kind, provider, rows, coverage, dataset in SOURCES:
        scheme = "fixture" if kind in ("listings", "bars", "suspensions", "splits") else None
        paths.append(write_source(directory, name, kind, provider, rows(), coverage, dataset=dataset, id_scheme=scheme))
    (directory / "kr-1997-imf.spec.json").write_text(json.dumps(spec(), indent=2, sort_keys=True) + "\n")
    return paths


if __name__ == "__main__":
    for path in build():
        print(path.relative_to(HERE))
