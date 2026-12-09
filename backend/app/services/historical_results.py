"""Portfolio valuation and same-period benchmark scoring."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from app.historical_ledger_models import historical_positions

UNIT = Decimal("0.00000001")


def amount(value):
    return Decimal(value).quantize(UNIT)


def convert(value, currency, base, rate):
    if currency == base:
        return value
    if rate is None:
        return None
    if (currency, base) == (rate.base_currency, rate.quote_currency):
        return value * rate.rate
    if (base, currency) == (rate.base_currency, rate.quote_currency):
        return value / rate.rate
    return None


def positions(market):
    return market.db.execute(select(historical_positions).where(
        historical_positions.c.session_id == market.session["id"]
    ).order_by(historical_positions.c.instrument_id)).mappings().all()


def benchmark(market):
    limit = market.spec.benchmark["max_carry_days"]
    floor = market.day - timedelta(days=limit)
    venue = market.spec.benchmark["venue"]
    day = next((market.day - timedelta(days=offset) for offset in range(limit + 1)
                if replace(market, day=market.day - timedelta(days=offset)).is_open(venue)), None)
    if day is None:
        return None
    return next((row for row in market.benchmark_bars(floor) if row.bar_date == day), None)


def mark(market, position):
    instrument_id = position["instrument_id"]
    if not any(row["instrument_id"] == instrument_id for row in market.universe()):
        return None
    venue = position["venue"]
    floor = max(market.spec.start, market.day - timedelta(days=15))
    rows = market.bars(instrument_id, floor)
    for row in reversed(rows):
        if row.bar_date == market.day or not market.is_open(venue) or market.suspended(instrument_id):
            return row
        break
    return None


def valuation(market):
    game = market.session
    base = game["currency"]
    rate = market.rate()
    start = replace(market, day=game["sim_start"])
    start_rate = start.rate()
    cash = game["cash"]
    live_value = cash
    frozen_value = game["frozen_fx_cash"]
    position_items = []
    universe = {row["instrument_id"]: row for row in market.universe()}
    for position in positions(market):
        row = mark(market, position)
        value = position["quantity"] * row.close if row is not None else None
        converted = convert(value, position["currency"], base, rate) if value is not None else None
        frozen = convert(value, position["currency"], base, start_rate) if value is not None else None
        live_value = live_value + converted if live_value is not None and converted is not None else None
        frozen_value = frozen_value + frozen if frozen_value is not None and frozen is not None else None
        identity = universe.get(position["instrument_id"])
        symbol = identity["symbol"] if identity else (
            market.alias(position["instrument_id"]) if market.blind else None
        )
        position_items.append({
            "symbol": symbol, "name": identity["name"] if identity else symbol,
            "venue": position["venue"] if identity and not market.blind else None,
            "quantity": position["quantity"], "value": converted, "cost": position["cost"],
        })
    return live_value, frozen_value, position_items


def score(market, *, days, traded):
    game = market.session
    base = game["currency"]
    starting_cash = game["starting_cash"]
    start = replace(market, day=game["sim_start"])
    value, frozen, _ = valuation(market)
    actual = float(value / starting_cash - 1) if value is not None else None
    first, last = benchmark(start), benchmark(market)
    usd = float(last.close / first.close - 1) if first and last else None
    comparison = None
    if usd is not None:
        first_value = convert(first.close, first.currency, base, start.rate())
        last_value = convert(last.close, last.currency, base, market.rate())
        if first_value is not None and last_value is not None:
            comparison = float(last_value / first_value - 1)
    display_usd = base != "USD" and comparison is None and market.spec.benchmark_fallback == "usd_labeled"
    elapsed = (market.day - start.day).days
    years = elapsed / 365.25
    pace = 1.07 ** years - 1
    checks = None
    if traded and not game["god_used"] and elapsed > 0:
        checks = {
            "preserved": actual >= 0 if actual is not None else None,
            "pace": actual >= pace if actual is not None else None,
            "benchmark": actual > comparison if actual is not None and comparison is not None else None,
        }
    def annualised(result):
        if elapsed >= 365 and result is not None:
            return (result + 1) ** (1 / years) - 1
        return None

    return {
        "value": value, "fund_return": actual, "benchmark_usd_return": usd,
        "benchmark_return": usd if display_usd else comparison,
        "benchmark_currency": "USD" if display_usd else base,
        "fx_effect": float((value - frozen) / starting_cash) if value is not None and frozen is not None else None,
        "annualised_fund": annualised(actual),
        "annualised_benchmark": annualised(usd if display_usd else comparison),
        "trading_days": days, "checks": checks,
        "stars": sum(check is True for check in checks.values()) if checks else None,
    }
