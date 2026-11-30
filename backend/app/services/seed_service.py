"""Idempotent demo seed / reset.

The `demo` account is a public showcase for reviewers, so on every boot it is
reset to a known-good baseline: three active games in different styles plus
three completed/archived earlier games. Every date is placed relative to the
day the seed runs, so the active games are always playable and their newest
record is yesterday's.

Active games are priced against the market at seed time. Each trade is stored
as a ratio of the ticker's current price, so cost bases, realized P/L and the
daily snapshot series all stay consistent with the live valuation the API
shows: the newest snapshot values holdings at the previous close, which makes
the first "daily change" after a boot reflect the move since the saved day. When live
quotes are unavailable the seed uses the static anchors below instead, so
seeding never depends on yfinance.

All deletes are strictly scoped to the demo user's id — other users' data is
never touched.
"""

import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import User, Holding, Transaction, GameSession, PortfolioSnapshot, Watchlist
from app.auth import hash_password
from app.services.game_session_service import get_current_session
from app.services.market_data_provider import DEFAULT_EXCHANGE_RATE
from app.services.stock_service import (
    KR_STOCK_NAMES_EN,
    US_STOCK_NAMES_EN,
)
from app.services.static_fundamentals import STATIC_FUNDAMENTALS

logger = logging.getLogger(__name__)

# Public so the frontend / docs can reference the same throwaway credentials.
DEMO_USERNAME = "demo"
DEMO_PASSWORD = "demo1234"

PRIMARY_TITLE = "Global Balanced Core"
QUOTE_TIMEOUT_SECONDS = 5

# Fallback prices (closes of 2026-11-27/28) used when a live quote is missing.
# Only the ratios in the game specs matter for the shape of the demo; these
# set its absolute size when Yahoo is unreachable.
STATIC_ANCHOR_PRICES: dict[str, float] = {
    "005930.KS": 188_500.0, "000660.KS": 1_214_000.0, "005380.KS": 279_750.0,
    "105560.KS": 144_600.0, "035420.KS": 163_100.0, "068270.KS": 222_000.0,
    "035720.KS": 31_150.0, "055550.KS": 84_200.0, "086790.KS": 117_900.0,
    "033780.KS": 173_500.0, "017670.KS": 66_800.0, "000270.KS": 98_400.0,
    "005490.KS": 261_500.0, "000810.KS": 546_000.0, "015760.KS": 26_550.0,
    "AAPL": 358.54, "MSFT": 492.85, "JPM": 322.96, "XOM": 160.18,
    "NVDA": 150.49, "AVGO": 312.34, "GOOGL": 274.96, "META": 628.96,
    "AMZN": 254.12, "TSLA": 400.0, "AMD": 424.54,
}
STATIC_EXCHANGE_RATE = 1328.88

# User-level watchlist starters (survive across games by design).
_WATCHLIST = [
    ("012450.KS", "KRX"),
    ("207940.KS", "KRX"),
    ("NFLX", "US"),
    ("ORCL", "US"),
    ("LLY", "US"),
]


@dataclass(frozen=True)
class Quote:
    current: float
    previous: float


@dataclass(frozen=True)
class MarketAnchor:
    quotes: dict[str, Quote]
    exchange_rate: float
    previous_exchange_rate: float
    live: bool


@dataclass(frozen=True)
class Trade:
    """One order, sized so the game's shape survives any price level.

    BUY spends up to `budget` KRW (converted at the seed rate for US tickers):
    at least one share, never more than the cash covers, skipped when not even
    one share is affordable. SELL closes `fraction` of the position (at least
    one share; nothing if the buy was skipped). `ratio` is the fill price as a
    fraction of the current price. EXCHANGE converts `budget` KRW to USD.
    """
    kind: str
    day: int
    ticker: str = ""
    budget: float = 0.0
    fraction: float = 0.0
    ratio: float = 1.0


@dataclass(frozen=True)
class ActiveGameSpec:
    title: str
    started_days_ago: int
    duration_days: int
    starting_balance_krw: float
    wiggle: float           # amplitude of the deterministic price noise
    trades: tuple[Trade, ...]


def _x(day: int, amount_krw: float) -> Trade:
    return Trade("EXCHANGE", day, budget=amount_krw)


def _b(day: int, ticker: str, budget_krw: float, ratio: float) -> Trade:
    return Trade("BUY", day, ticker, budget=budget_krw, ratio=ratio)


def _s(day: int, ticker: str, fraction: float, ratio: float) -> Trade:
    return Trade("SELL", day, ticker, fraction=fraction, ratio=ratio)


# Three styles: a diversified KR/US core, a concentrated US tech book with
# fast rotation, and a KRW-only buy-and-hold dividend book.
_ACTIVE_GAMES = (
    ActiveGameSpec(
        title=PRIMARY_TITLE,
        started_days_ago=41,
        duration_days=90,
        starting_balance_krw=10_000_000.0,
        wiggle=0.018,
        trades=(
            _x(0, 4_000_000.0),
            _b(0, "005930.KS", 1_200_000.0, 0.86),
            _b(1, "000660.KS", 1_100_000.0, 0.88),
            _b(1, "AAPL", 900_000.0, 0.91),
            _b(2, "005380.KS", 1_000_000.0, 0.95),
            _b(2, "MSFT", 700_000.0, 1.03),
            _b(3, "105560.KS", 800_000.0, 0.96),
            _b(3, "JPM", 850_000.0, 0.96),
            _b(4, "035720.KS", 650_000.0, 1.10),
            _b(5, "035420.KS", 800_000.0, 1.05),
            _b(6, "XOM", 620_000.0, 0.93),
            _b(8, "NVDA", 700_000.0, 0.84),
            _s(26, "035720.KS", 1.0, 1.02),      # cut the Kakao loser
            _b(27, "068270.KS", 650_000.0, 0.98),  # rotate into Celltrion
            _s(30, "005930.KS", 0.375, 1.03),    # partial take-profit
            _s(33, "NVDA", 0.5, 1.01),
            _b(35, "GOOGL", 380_000.0, 0.95),
        ),
    ),
    ActiveGameSpec(
        title="US Tech Momentum",
        started_days_ago=24,
        duration_days=60,
        starting_balance_krw=20_000_000.0,
        wiggle=0.03,
        trades=(
            _x(0, 18_000_000.0),
            _b(0, "NVDA", 3_500_000.0, 0.93),
            _b(1, "AVGO", 3_000_000.0, 0.90),
            _b(1, "MSFT", 2_600_000.0, 0.98),
            _b(2, "META", 2_400_000.0, 0.96),
            _b(3, "TSLA", 2_300_000.0, 1.08),
            _b(5, "AMZN", 1_900_000.0, 0.94),
            _b(8, "AMD", 1_900_000.0, 0.87),
            _x(12, 1_500_000.0),
            _s(14, "TSLA", 1.0, 0.95),           # stop-loss
            _b(15, "GOOGL", 1_400_000.0, 0.97),
            _s(20, "AMD", 0.5, 1.02),            # trim the winner
            _b(21, "NVDA", 1_000_000.0, 0.98),
        ),
    ),
    ActiveGameSpec(
        title="Korea Dividend Value",
        started_days_ago=63,
        duration_days=120,
        starting_balance_krw=15_000_000.0,
        wiggle=0.012,
        trades=(
            _b(0, "105560.KS", 2_400_000.0, 0.91),
            _b(0, "055550.KS", 2_200_000.0, 0.89),
            _b(2, "033780.KS", 1_700_000.0, 0.98),
            _b(3, "017670.KS", 1_600_000.0, 0.95),
            _b(6, "000270.KS", 1_300_000.0, 0.86),
            _b(10, "000810.KS", 1_450_000.0, 0.88),
            _b(14, "015760.KS", 1_000_000.0, 0.93),
            _b(30, "086790.KS", 1_100_000.0, 0.95),
            _s(48, "000270.KS", 0.34, 1.01),
            _b(50, "005490.KS", 800_000.0, 0.97),
        ),
    ),
)


@dataclass(frozen=True)
class RoundTrip:
    ticker: str
    quantity: float
    buy_price: float
    sell_price: float
    buy_day: int
    sell_day: int


@dataclass(frozen=True)
class SnapshotPoint:
    day: int
    value_factor: float


@dataclass(frozen=True)
class ClosedGameSpec:
    title: str
    status: str
    started_days_ago: int
    duration_days: int
    starting_balance_krw: float
    round_trips: tuple[RoundTrip, ...]
    snapshots: tuple[SnapshotPoint, ...]


# Ended games are fully realized, so they never depend on live prices.
_CLOSED_GAMES = (
    ClosedGameSpec(
        title="Spring Growth Sprint",
        status="completed",
        started_days_ago=190,
        duration_days=45,
        starting_balance_krw=10_000_000.0,
        round_trips=(
            RoundTrip("000660.KS", 10, 420_000.0, 448_000.0, 1, 25),
            RoundTrip("035420.KS", 15, 210_000.0, 227_000.0, 4, 32),
            RoundTrip("068270.KS", 12, 170_000.0, 179_000.0, 7, 42),
        ),
        snapshots=(
            SnapshotPoint(0, 1.0),
            SnapshotPoint(7, 0.991),
            SnapshotPoint(15, 1.008),
            SnapshotPoint(24, 1.026),
            SnapshotPoint(34, 1.045),
            SnapshotPoint(45, 1.0643),
        ),
    ),
    ClosedGameSpec(
        title="Value Rebound Test",
        status="archived",
        started_days_ago=150,
        duration_days=45,
        starting_balance_krw=8_000_000.0,
        round_trips=(
            RoundTrip("005380.KS", 20, 230_000.0, 224_000.0, 1, 25),
            RoundTrip("051910.KS", 10, 280_000.0, 276_000.0, 4, 32),
            RoundTrip("105560.KS", 5, 120_000.0, 125_000.0, 7, 42),
        ),
        snapshots=(
            SnapshotPoint(0, 1.0),
            SnapshotPoint(8, 0.982),
            SnapshotPoint(16, 0.963),
            SnapshotPoint(25, 0.978),
            SnapshotPoint(35, 0.971),
            SnapshotPoint(45, 0.983125),
        ),
    ),
    ClosedGameSpec(
        title="AI & Chips Rotation",
        status="completed",
        started_days_ago=110,
        duration_days=30,
        starting_balance_krw=20_000_000.0,
        round_trips=(
            RoundTrip("000660.KS", 20, 440_000.0, 452_000.0, 1, 19),
            RoundTrip("005930.KS", 25, 275_000.0, 281_000.0, 3, 24),
            RoundTrip("035420.KS", 15, 215_000.0, 225_000.0, 5, 29),
        ),
        snapshots=(
            SnapshotPoint(0, 1.0),
            SnapshotPoint(5, 0.986),
            SnapshotPoint(11, 1.008),
            SnapshotPoint(17, 1.021),
            SnapshotPoint(24, 1.018),
            SnapshotPoint(30, 1.027),
        ),
    ),
)


def demo_tickers() -> list[str]:
    tickers = {t.ticker for spec in _ACTIVE_GAMES for t in spec.trades if t.kind != "EXCHANGE"}
    return sorted(tickers)


def static_anchor() -> MarketAnchor:
    return MarketAnchor(
        quotes={t: Quote(p, p) for t, p in STATIC_ANCHOR_PRICES.items()},
        exchange_rate=DEFAULT_EXCHANGE_RATE,
        previous_exchange_rate=DEFAULT_EXCHANGE_RATE,
        live=False,
    )


def _valid_price(value) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def load_market_anchor(
    timeout: float = QUOTE_TIMEOUT_SECONDS,
    *,
    now: datetime | None = None,
    deadline: float | None = None,
) -> MarketAnchor:
    """Fetch current/previous closes for the demo tickers in one batch.

    Bounded by `timeout` so a slow Yahoo can't hold up startup; any ticker
    that doesn't come back keeps its static anchor.
    """
    from app.services.market_data_provider import fetch_market_closes, fetch_ticker_closes

    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    yesterday = today - timedelta(days=1)
    tickers = demo_tickers()
    fallback = static_anchor()
    quote_deadline = time.monotonic() + timeout
    if deadline is not None:
        quote_deadline = min(quote_deadline, deadline)

    def remaining():
        return max(0, quote_deadline - time.monotonic())

    if time.monotonic() >= quote_deadline:
        logger.info("Demo seed using static prices: startup quote deadline reached")
        return fallback

    live_quotes = {}
    fx = None
    pool = ThreadPoolExecutor(max_workers=4)
    try:
        batch = pool.submit(fetch_market_closes, tickers, previous_through=yesterday)
        exchange = pool.submit(fetch_ticker_closes, "KRW=X", previous_through=yesterday)
        try:
            closes = batch.result(timeout=remaining())
        except Exception as exc:
            logger.warning("Demo seed using static prices: %s", exc or "quote timeout")
            closes = {}

        for ticker, (current, previous) in closes.items():
            if ticker in fallback.quotes and _valid_price(current) and _valid_price(previous):
                live_quotes[ticker] = Quote(float(current), float(previous))

        if time.monotonic() < quote_deadline:
            retries = {
                pool.submit(fetch_ticker_closes, ticker, previous_through=yesterday): ticker
                for ticker in tickers if ticker not in live_quotes
            }
            done, _ = wait(retries, timeout=remaining())
            for future in done:
                pair = future.result()
                if pair is not None:
                    live_quotes[retries[future]] = Quote(*pair)
        try:
            fx = exchange.result(timeout=remaining())
        except TimeoutError:
            logger.warning("Demo seed using static exchange rate: quote timeout")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    rate, previous_rate = fx or (fallback.exchange_rate, fallback.previous_exchange_rate)
    logger.info("Demo seed priced %d/%d tickers live", len(live_quotes), len(tickers))
    return MarketAnchor(
        quotes={**fallback.quotes, **live_quotes},
        exchange_rate=round(float(rate), 2),
        previous_exchange_rate=round(float(previous_rate), 2),
        live=bool(live_quotes) or fx is not None,
    )


def _name_for(ticker: str) -> str:
    return KR_STOCK_NAMES_EN.get(ticker) or US_STOCK_NAMES_EN.get(ticker) or ticker


def _is_kr(ticker: str) -> bool:
    return ticker.endswith(".KS")


def _round_price(ticker: str, price: float) -> float:
    if _is_kr(ticker):
        step = 50.0 if price < 100_000 else 100.0
        return max(step, round(price / step) * step)
    return round(price, 2)


def _reset_demo_rows(db: Session, user_id: int) -> None:
    """Delete all demo-owned rows. Scoped to user_id only — never touches
    other users."""
    for model in (PortfolioSnapshot, Transaction, Holding, Watchlist):
        db.query(model).filter(model.user_id == user_id).delete(synchronize_session=False)
    db.query(GameSession).filter(GameSession.user_id == user_id).delete(synchronize_session=False)


def _ticker_phase(ticker: str) -> float:
    return sum(ord(c) for c in ticker) % 628 / 100.0


def _price_path(spec: ActiveGameSpec, ticker: str, quote: Quote) -> dict[int, float]:
    """Daily price for `ticker` from its first trade through yesterday.

    The path passes exactly through every fill price and ends at the previous
    close yesterday; between those points it interpolates with a small,
    deterministic wobble that is zero at each waypoint.
    """
    last_day = spec.started_days_ago - 1
    points: dict[int, float] = {}
    for trade in spec.trades:
        if trade.ticker == ticker:
            points[trade.day] = trade.ratio * quote.current
    points[last_day] = quote.previous
    days = sorted(points)
    phase = _ticker_phase(ticker)
    path: dict[int, float] = {}
    for left, right in zip(days, days[1:]):
        for day in range(left, right + 1):
            t = (day - left) / (right - left)
            base = points[left] + (points[right] - points[left]) * t
            wobble = spec.wiggle * math.sin(math.pi * t) * math.sin(day * 1.3 + phase)
            path[day] = base * (1 + wobble)
    if len(days) == 1:
        path[days[0]] = points[days[0]]
    return path


def _build_active_game(
    db: Session,
    user: User,
    spec: ActiveGameSpec,
    today: datetime,
    anchor: MarketAnchor,
) -> None:
    """Replay `spec` into a session, holdings, transactions and one snapshot
    per day. Raises ValueError if the prices would overdraw either currency."""
    start = today - timedelta(days=spec.started_days_ago)
    rate = anchor.exchange_rate
    last_day = spec.started_days_ago - 1
    if any(trade.day >= last_day for trade in spec.trades):
        raise ValueError(f"{spec.title}: trades must end before yesterday")

    session = GameSession(
        user_id=user.id,
        title=spec.title,
        status="active",
        starting_balance_krw=spec.starting_balance_krw,
        starting_balance_usd=0.0,
        cash_krw=spec.starting_balance_krw,
        cash_usd=0.0,
        duration_days=spec.duration_days,
        start_date=start,
        end_date=start + timedelta(days=spec.duration_days),
        is_active=True,
        created_at=start,
        updated_at=start + timedelta(days=max(t.day for t in spec.trades), hours=20),
    )
    db.add(session)
    db.flush()

    paths = {
        ticker: _price_path(spec, ticker, anchor.quotes[ticker])
        for ticker in {t.ticker for t in spec.trades if t.kind != "EXCHANGE"}
    }
    positions: dict[str, list[float]] = {}   # ticker -> [quantity, avg_price]
    trades_by_day: dict[int, list[Trade]] = {}
    for trade in spec.trades:
        trades_by_day.setdefault(trade.day, []).append(trade)

    cash_krw, cash_usd = spec.starting_balance_krw, 0.0
    for day in range(spec.started_days_ago):
        for index, trade in enumerate(trades_by_day.get(day, [])):
            if trade.kind == "EXCHANGE":
                stamp = start + timedelta(days=day, minutes=30 + index)
                converted = round(trade.budget / rate, 2)
                cash_krw -= trade.budget
                cash_usd += converted
                db.add(Transaction(
                    user_id=user.id, game_session_id=session.id,
                    ticker="KRW/USD", name="Currency Exchange", market="FX",
                    transaction_type="EXCHANGE", quantity=1, price=rate,
                    currency="KRW", sector="Currency", industry="Foreign Exchange",
                    total_amount=trade.budget, realized_pnl=0.0, created_at=stamp,
                ))
                continue

            kr = _is_kr(trade.ticker)
            # KR orders inside Seoul hours, US orders inside New York hours.
            stamp = start + timedelta(days=day, hours=(1 if kr else 15) + index % 5, minutes=7 * index % 60)
            price = _round_price(trade.ticker, anchor.quotes[trade.ticker].current * trade.ratio)
            pos = positions.setdefault(trade.ticker, [0.0, 0.0])
            if trade.kind == "BUY":
                wanted = max(1, int(trade.budget / (price * (1.0 if kr else rate))))
                quantity = min(wanted, int((cash_krw if kr else cash_usd) / price))
            else:
                quantity = min(pos[0], max(1, round(pos[0] * trade.fraction)))
            if quantity <= 0:
                continue  # a share costs more than this game can spend: skip it
            total = round(price * quantity, 2)
            realized = 0.0
            if trade.kind == "BUY":
                pos[1] = (pos[1] * pos[0] + total) / (pos[0] + quantity)
                pos[0] += quantity
                if kr:
                    cash_krw -= total
                else:
                    cash_usd -= total
            else:
                realized = round((price - pos[1]) * quantity, 2)
                pos[0] -= quantity
                if kr:
                    cash_krw += total
                else:
                    cash_usd += total
            if cash_krw < 0 or cash_usd < 0:
                raise ValueError(f"{spec.title}: cash overdrawn on day {day}")

            sector, industry = STATIC_FUNDAMENTALS.get(trade.ticker, (None, None))
            db.add(Transaction(
                user_id=user.id, game_session_id=session.id,
                ticker=trade.ticker, name=_name_for(trade.ticker),
                market="KRX" if kr else "US", transaction_type=trade.kind,
                quantity=quantity, price=price, currency="KRW" if kr else "USD",
                sector=sector, industry=industry, total_amount=total,
                realized_pnl=realized, created_at=stamp,
            ))

        # End-of-day snapshot, after the US close.
        snapshot_rate = anchor.previous_exchange_rate if day == last_day else rate
        holdings_value = sum(
            qty * paths[ticker][day] * (1.0 if _is_kr(ticker) else snapshot_rate)
            for ticker, (qty, _) in positions.items()
            if qty > 0
        )
        db.add(PortfolioSnapshot(
            user_id=user.id, game_session_id=session.id,
            total_value_krw=round(cash_krw + cash_usd * snapshot_rate + holdings_value, 2),
            total_holdings_value_krw=round(holdings_value, 2),
            cash_krw=round(cash_krw, 2), cash_usd=round(cash_usd, 2),
            exchange_rate=snapshot_rate,
            created_at=start + timedelta(days=day, hours=21, minutes=30),
        ))

    for ticker, (qty, avg_price) in sorted(positions.items()):
        if qty <= 0:
            continue
        kr = _is_kr(ticker)
        sector, industry = STATIC_FUNDAMENTALS.get(ticker, (None, None))
        db.add(Holding(
            user_id=user.id, game_session_id=session.id,
            ticker=ticker, name=_name_for(ticker), market="KRX" if kr else "US",
            sector=sector, industry=industry, quantity=qty,
            avg_price=round(avg_price, 2 if not kr else 0),
            currency="KRW" if kr else "USD",
        ))

    session.cash_krw = round(cash_krw, 2)
    session.cash_usd = round(cash_usd, 2)


def _add_equity_transaction(
    db: Session,
    user: User,
    session: GameSession,
    *,
    kind: str,
    ticker: str,
    quantity: float,
    price: float,
    created_at: datetime,
    realized_pnl: float = 0.0,
) -> None:
    market = "KRX" if _is_kr(ticker) else "US"
    currency = "KRW" if market == "KRX" else "USD"
    sector, industry = STATIC_FUNDAMENTALS.get(ticker, (None, None))
    db.add(Transaction(
        user_id=user.id,
        game_session_id=session.id,
        ticker=ticker,
        name=_name_for(ticker),
        market=market,
        transaction_type=kind,
        quantity=quantity,
        price=price,
        currency=currency,
        sector=sector,
        industry=industry,
        total_amount=round(quantity * price, 2),
        realized_pnl=round(realized_pnl, 2),
        created_at=created_at,
    ))


def _cash_after_closed_trades(
    starting_balance: float,
    round_trips: tuple[RoundTrip, ...],
    day: int,
) -> float:
    cash = starting_balance
    for trade in round_trips:
        if trade.buy_day <= day:
            cash -= trade.quantity * trade.buy_price
        if trade.sell_day <= day:
            cash += trade.quantity * trade.sell_price
    return round(cash, 2)


def _seed_closed_game(db: Session, user: User, spec: ClosedGameSpec, today: datetime) -> None:
    start = today - timedelta(days=spec.started_days_ago)
    duration_days = spec.duration_days
    starting_balance = spec.starting_balance_krw
    round_trips = spec.round_trips
    completed_at = start + timedelta(days=duration_days, hours=18)
    realized_total = sum(
        (trade.sell_price - trade.buy_price) * trade.quantity
        for trade in round_trips
    )
    final_value = round(starting_balance + realized_total, 2)
    final_return_pct = round((realized_total / starting_balance) * 100, 4)

    session = GameSession(
        user_id=user.id,
        title=spec.title,
        status=spec.status,
        starting_balance_krw=starting_balance,
        starting_balance_usd=0.0,
        cash_krw=final_value,
        cash_usd=0.0,
        duration_days=duration_days,
        start_date=start,
        end_date=start + timedelta(days=duration_days),
        is_active=False,
        final_value_krw=final_value,
        final_return_pct=final_return_pct,
        created_at=start,
        updated_at=completed_at,
        completed_at=completed_at,
    )
    db.add(session)
    db.flush()

    for trade in round_trips:
        _add_equity_transaction(
            db, user, session, kind="BUY", ticker=trade.ticker,
            quantity=trade.quantity, price=trade.buy_price,
            created_at=start + timedelta(days=trade.buy_day, hours=5),
        )
        _add_equity_transaction(
            db, user, session, kind="SELL", ticker=trade.ticker,
            quantity=trade.quantity, price=trade.sell_price,
            realized_pnl=(trade.sell_price - trade.buy_price) * trade.quantity,
            created_at=start + timedelta(days=trade.sell_day, hours=5),
        )

    for point in spec.snapshots:
        total_value = round(starting_balance * point.value_factor, 2)
        cash_krw = _cash_after_closed_trades(starting_balance, round_trips, point.day)
        db.add(PortfolioSnapshot(
            user_id=user.id,
            game_session_id=session.id,
            total_value_krw=total_value,
            total_holdings_value_krw=round(total_value - cash_krw, 2),
            cash_krw=cash_krw,
            cash_usd=0.0,
            exchange_rate=STATIC_EXCHANGE_RATE,
            created_at=start + timedelta(days=point.day, hours=8),
        ))


def _seed_all(db: Session, user: User, today: datetime, anchor: MarketAnchor) -> None:
    for spec in _ACTIVE_GAMES:
        _build_active_game(db, user, spec, today, anchor)
    for spec in _CLOSED_GAMES:
        _seed_closed_game(db, user, spec, today)
    for ticker, market in _WATCHLIST:
        db.add(Watchlist(user_id=user.id, ticker=ticker, name=_name_for(ticker), market=market))


def _rebuild(db: Session, today: datetime, anchor: MarketAnchor) -> None:
    first_start = today - timedelta(days=max(s.started_days_ago for s in _CLOSED_GAMES))
    user = db.query(User).filter(User.username == DEMO_USERNAME).first()
    if user is None:
        user = User(
            username=DEMO_USERNAME,
            hashed_password=hash_password(DEMO_PASSWORD),
            created_at=first_start,
        )
        db.add(user)
        db.flush()  # assign user.id
    else:
        _reset_demo_rows(db, user.id)

    _seed_all(db, user, today, anchor)
    db.flush()
    # Legacy mirror for old routes that still read User.balance_*.
    current = get_current_session(db, user, now=today)
    user.balance_krw = current.cash_krw
    user.balance_usd = current.cash_usd


def seed_demo(
    db: Session,
    now: datetime | None = None,
    anchor: MarketAnchor | None = None,
) -> bool:
    """Create or reset the public demo account to its baseline. Runs on every
    boot; returns True when the demo state was (re)built.

    `anchor` supplies the prices; without one the static anchors are used, so
    tests and offline boots stay deterministic.
    """
    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    anchor = anchor or static_anchor()
    try:
        _rebuild(db, today, anchor)
    except ValueError as exc:
        db.rollback()
        if not anchor.live:
            raise
        # A live price moved far enough to overdraw a game's cash: fall back
        # to the static anchors, which the tests prove are consistent.
        logger.warning("Demo seed falling back to static prices: %s", exc)
        anchor = static_anchor()
        _rebuild(db, today, anchor)

    db.commit()
    logger.info(
        "Demo account '%s' reset to showcase baseline (%s prices)",
        DEMO_USERNAME,
        "live" if anchor.live else "static",
    )
    return True
