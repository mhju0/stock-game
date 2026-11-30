"""Demo seed/reset: baseline shape, idempotent reset, strict user scoping."""

from datetime import datetime, timedelta, timezone
from threading import Barrier, Event

import pytest

from app.models import User, Holding, Transaction, GameSession, PortfolioSnapshot, Watchlist
from app.services.game_session_service import get_current_session, resolve_session_lifecycle_state
from app.services import seed_service
from app.services.seed_service import (
    seed_demo,
    DEMO_USERNAME,
    PRIMARY_TITLE,
    MarketAnchor,
    Quote,
    load_market_anchor,
    static_anchor,
)

ACTIVE_TITLES = (PRIMARY_TITLE, "US Tech Momentum", "Korea Dividend Value")


def _demo(db):
    return db.query(User).filter(User.username == DEMO_USERNAME).first()


def test_seed_creates_session_scoped_baseline(db_session):
    assert seed_demo(db_session) is True
    user = _demo(db_session)
    assert user is not None

    sessions = db_session.query(GameSession).filter(GameSession.user_id == user.id).all()
    assert len(sessions) == 6
    assert {session.title for session in sessions} == {
        *ACTIVE_TITLES,
        "Spring Growth Sprint",
        "Value Rebound Test",
        "AI & Chips Rotation",
    }
    session = next(session for session in sessions if session.title == PRIMARY_TITLE)
    assert session.status == "active"
    assert session.starting_balance_krw == 10_000_000.0
    current = get_current_session(db_session, user)
    assert current.title == "US Tech Momentum"
    assert (user.balance_krw, user.balance_usd) == (current.cash_krw, current.cash_usd)

    holdings = db_session.query(Holding).filter(Holding.user_id == user.id).all()
    # Every holding is session-scoped (no legacy NULL-session rows).
    session_ids = {item.id for item in sessions}
    assert holdings and all(h.game_session_id in session_ids for h in holdings)
    primary_holdings = [holding for holding in holdings if holding.game_session_id == session.id]
    # Sector diversity: at least 5 distinct sectors across KR and US markets.
    assert len({h.sector for h in primary_holdings}) >= 5
    assert {h.market for h in primary_holdings} == {"KRX", "US"}

    txs = (
        db_session.query(Transaction)
        .filter(Transaction.user_id == user.id, Transaction.game_session_id == session.id)
        .all()
    )
    assert all(t.game_session_id == session.id for t in txs)
    kinds = {t.transaction_type for t in txs}
    assert {"BUY", "SELL", "EXCHANGE"} <= kinds
    # The sells include both a realized gain and a realized loss.
    sells = [t for t in txs if t.transaction_type == "SELL"]
    assert any(t.realized_pnl > 0 for t in sells)
    assert any(t.realized_pnl < 0 for t in sells)

    # Cash never went negative while replaying, and ends positive in both currencies.
    assert session.cash_krw > 0
    assert session.cash_usd > 0

    # Snapshot series covers the backdated window so charts render immediately.
    snaps = (
        db_session.query(PortfolioSnapshot)
        .filter(
            PortfolioSnapshot.user_id == user.id,
            PortfolioSnapshot.game_session_id == session.id,
        )
        .order_by(PortfolioSnapshot.created_at)
        .all()
    )
    # One snapshot per day from the start through yesterday.
    days = [_aware(s.created_at).date() for s in snaps]
    assert days[0] == _aware(session.start_date).date()
    assert all((b - a).days == 1 for a, b in zip(days, days[1:]))
    assert days[-1] == datetime.now(timezone.utc).date() - timedelta(days=1)
    assert all(s.game_session_id == session.id for s in snaps)
    assert snaps[0].total_value_krw > 0
    first_day_buys = [
        t for t in txs
        if t.transaction_type == "BUY" and _aware(t.created_at).date() == days[0]
    ]
    assert snaps[0].total_holdings_value_krw == sum(t.total_amount for t in first_day_buys)

    assert db_session.query(Watchlist).filter(Watchlist.user_id == user.id).count() > 0


def _aware(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@pytest.mark.parametrize("now", [
    datetime(2026, 7, 15, 0, 0, tzinfo=timezone.utc),
    datetime(2026, 11, 12, 2, 13, tzinfo=timezone.utc),
    datetime(2027, 3, 1, 23, 59, tzinfo=timezone.utc),
])
def test_seed_is_anchored_to_the_day_it_runs(db_session, now):
    seed_demo(db_session, now=now)
    user = _demo(db_session)
    sessions = db_session.query(GameSession).filter(GameSession.user_id == user.id).all()
    by_title = {session.title: session for session in sessions}

    # Both showcase games are playable on the day of the seed, with time left.
    for title in ACTIVE_TITLES:
        session = by_title[title]
        assert resolve_session_lifecycle_state(session, now) == "active"
        assert _aware(session.end_date) - now > timedelta(days=30)
        assert _aware(session.start_date) < now

    # The history keeps its shape: the spacing between games never changes.
    primary_start = _aware(by_title[PRIMARY_TITLE].start_date)
    assert {
        title: (primary_start - _aware(session.start_date)).days
        for title, session in by_title.items()
    } == {
        PRIMARY_TITLE: 0,
        "US Tech Momentum": -17,
        "Korea Dividend Value": 22,
        "AI & Chips Rotation": 69,
        "Value Rebound Test": 109,
        "Spring Growth Sprint": 149,
    }
    for title in ("AI & Chips Rotation", "Value Rebound Test", "Spring Growth Sprint"):
        assert _aware(by_title[title].end_date) < now

    # Nothing in the seeded record is dated after the seed ran.
    stamps = [
        row.created_at
        for model in (Transaction, PortfolioSnapshot)
        for row in db_session.query(model).filter(model.user_id == user.id)
    ]
    assert stamps and all(_aware(stamp) <= now for stamp in stamps)
    newest_snapshot = max(
        _aware(row.created_at)
        for row in db_session.query(PortfolioSnapshot).filter(PortfolioSnapshot.user_id == user.id)
    )
    assert now - newest_snapshot < timedelta(days=2)


def test_seed_without_a_clock_uses_today(db_session):
    seed_demo(db_session)
    user = _demo(db_session)
    primary = db_session.query(GameSession).filter(
        GameSession.user_id == user.id,
        GameSession.title == PRIMARY_TITLE,
    ).one()

    assert resolve_session_lifecycle_state(primary) == "active"


def test_seed_creates_natural_game_history(db_session):
    seed_demo(db_session)
    user = _demo(db_session)
    sessions = (
        db_session.query(GameSession)
        .filter(GameSession.user_id == user.id)
        .order_by(GameSession.start_date.desc())
        .all()
    )

    assert [session.status for session in sessions] == [
        "active",
        "active",
        "active",
        "completed",
        "archived",
        "completed",
    ]

    history = [session for session in sessions if session.status != "active"]
    assert all(session.completed_at is not None for session in history)
    assert all(session.final_value_krw is not None for session in history)
    assert all(-2.0 < session.final_return_pct < 7.0 for session in history)

    for session in history:
        assert not db_session.query(Holding).filter(
            Holding.user_id == user.id,
            Holding.game_session_id == session.id,
        ).count()
        assert db_session.query(Transaction).filter(
            Transaction.user_id == user.id,
            Transaction.game_session_id == session.id,
        ).count() >= 4
        snapshots = (
            db_session.query(PortfolioSnapshot)
            .filter(
                PortfolioSnapshot.user_id == user.id,
                PortfolioSnapshot.game_session_id == session.id,
            )
            .order_by(PortfolioSnapshot.created_at)
            .all()
        )
        assert len(snapshots) >= 6
        assert all(snapshot.cash_krw >= 0 for snapshot in snapshots)
        assert all(snapshot.total_holdings_value_krw >= 0 for snapshot in snapshots)
        assert snapshots[-1].total_value_krw == session.final_value_krw
        assert snapshots[-1].cash_krw == session.cash_krw

    active = [session for session in sessions if session.status == "active"]
    for session in active:
        assert db_session.query(Holding).filter(
            Holding.user_id == user.id,
            Holding.game_session_id == session.id,
        ).count() >= 3
        assert db_session.query(PortfolioSnapshot).filter(
            PortfolioSnapshot.user_id == user.id,
            PortfolioSnapshot.game_session_id == session.id,
        ).count() >= 6


def test_seed_resets_drift_without_duplicating(db_session):
    seed_demo(db_session)
    user = _demo(db_session)
    session = db_session.query(GameSession).filter(
        GameSession.user_id == user.id,
        GameSession.title == PRIMARY_TITLE,
    ).one()

    # A visitor "dirties" the demo: extra holding + emptied cash.
    db_session.add(Holding(
        user_id=user.id, game_session_id=session.id, ticker="ZZZZ",
        name="Drift Corp", market="US", quantity=99, avg_price=1.0, currency="USD",
    ))
    session.cash_krw = 0.0
    db_session.commit()
    # Drop our stale references before the service bulk-deletes those rows
    # (SQLite reuses PKs, which would otherwise collide in the identity map).
    db_session.expunge_all()

    seed_demo(db_session)

    users = db_session.query(User).filter(User.username == DEMO_USERNAME).all()
    assert len(users) == 1  # same account, never duplicated
    sessions = db_session.query(GameSession).filter(GameSession.user_id == users[0].id).all()
    assert len(sessions) == 6
    tickers = {h.ticker for h in db_session.query(Holding).filter(Holding.user_id == users[0].id)}
    assert "ZZZZ" not in tickers  # drift wiped
    primary = next(item for item in sessions if item.title == PRIMARY_TITLE)
    assert primary.cash_krw > 0  # baseline restored


def test_seed_never_touches_other_users(db_session):
    start = datetime(2026, 6, 1, tzinfo=timezone.utc)
    other = User(
        username="realuser", hashed_password="x",
        balance_krw=5_000.0, balance_usd=1.0,
        created_at=start,
    )
    db_session.add(other)
    db_session.flush()
    other_session = GameSession(
        user_id=other.id,
        title="Keep Session",
        status="active",
        starting_balance_krw=5_000.0,
        starting_balance_usd=1.0,
        cash_krw=5_000.0,
        cash_usd=1.0,
        duration_days=30,
        start_date=start,
        end_date=start + timedelta(days=30),
        is_active=True,
        created_at=start,
    )
    db_session.add(other_session)
    db_session.flush()
    keep = Holding(
        user_id=other.id, game_session_id=other_session.id, ticker="KEEP",
        name="Keep Corp", market="US", quantity=1, avg_price=10.0, currency="USD",
    )
    db_session.add_all([
        keep,
        Transaction(
            user_id=other.id,
            game_session_id=other_session.id,
            ticker="KEEP",
            name="Keep Corp",
            market="US",
            transaction_type="BUY",
            quantity=1,
            price=10.0,
            currency="USD",
            total_amount=10.0,
            realized_pnl=0.0,
            created_at=start,
        ),
        PortfolioSnapshot(
            user_id=other.id,
            game_session_id=other_session.id,
            total_value_krw=5_000.0,
            total_holdings_value_krw=0.0,
            cash_krw=5_000.0,
            cash_usd=1.0,
            exchange_rate=1_500.0,
            created_at=start,
        ),
        Watchlist(user_id=other.id, ticker="KEEP", name="Keep Corp", market="US"),
    ])
    db_session.commit()

    seed_demo(db_session)   # creates demo
    seed_demo(db_session)   # resets demo

    survivors = db_session.query(Holding).filter(Holding.user_id == other.id).all()
    assert [h.ticker for h in survivors] == ["KEEP"]
    assert db_session.query(GameSession).filter(
        GameSession.user_id == other.id,
        GameSession.title == "Keep Session",
    ).count() == 1
    assert db_session.query(Transaction).filter(
        Transaction.user_id == other.id,
        Transaction.ticker == "KEEP",
    ).count() == 1
    assert db_session.query(PortfolioSnapshot).filter(
        PortfolioSnapshot.user_id == other.id,
    ).count() == 1
    assert db_session.query(Watchlist).filter(
        Watchlist.user_id == other.id,
        Watchlist.ticker == "KEEP",
    ).count() == 1
    refreshed = db_session.query(User).filter(User.username == "realuser").one()
    assert refreshed.balance_krw == 5_000.0
    assert refreshed.balance_usd == 1.0


def _live_anchor(scale: float = 1.0) -> MarketAnchor:
    """Prices unlike the static anchors, with a distinct previous close."""
    base = static_anchor()
    return MarketAnchor(
        quotes={t: Quote(q.current * scale * 1.1, q.current * scale) for t, q in base.quotes.items()},
        exchange_rate=1400.0,
        previous_exchange_rate=1360.0,
        live=True,
    )


def _live_value(db, session, anchor):
    holdings = db.query(Holding).filter(Holding.game_session_id == session.id).all()
    rate = anchor.exchange_rate
    return session.cash_krw + session.cash_usd * rate + sum(
        h.quantity * anchor.quotes[h.ticker].current * (1 if h.currency == "KRW" else rate)
        for h in holdings
    )


def test_live_prices_anchor_cost_basis_and_chart(db_session):
    anchor = _live_anchor()
    seed_demo(db_session, anchor=anchor)
    user = _demo(db_session)
    active = db_session.query(GameSession).filter(
        GameSession.user_id == user.id, GameSession.status == "active",
    ).all()
    assert {s.title for s in active} == set(ACTIVE_TITLES)

    for session in active:
        snaps = (
            db_session.query(PortfolioSnapshot)
            .filter(PortfolioSnapshot.game_session_id == session.id)
            .order_by(PortfolioSnapshot.created_at)
            .all()
        )
        last = snaps[-1]
        assert last.cash_krw == session.cash_krw
        assert last.cash_usd == session.cash_usd
        # The saved day uses both the earlier close and the earlier FX rate.
        positions = db_session.query(Holding).filter(Holding.game_session_id == session.id).all()
        previous_holdings = sum(
            h.quantity * anchor.quotes[h.ticker].previous * (1360.0 if h.currency == "USD" else 1.0)
            for h in positions
        )
        assert last.total_holdings_value_krw == pytest.approx(previous_holdings, abs=0.01)
        assert last.total_value_krw == pytest.approx(
            previous_holdings + session.cash_krw + session.cash_usd * 1360.0, abs=0.01,
        )
        assert last.exchange_rate == 1360.0
        assert all(s.exchange_rate == 1400.0 for s in snaps[:-1])
        assert all(s.cash_krw >= 0 and s.cash_usd >= 0 for s in snaps)

        # Fills are priced as a ratio of the live price.
        for holding in db_session.query(Holding).filter(Holding.game_session_id == session.id):
            assert 0.75 < holding.avg_price / anchor.quotes[holding.ticker].current < 1.15

        exchange = db_session.query(Transaction).filter(
            Transaction.game_session_id == session.id,
            Transaction.transaction_type == "EXCHANGE",
        ).all()
        assert all(t.price == 1400.0 for t in exchange)


def test_styles_differ(db_session):
    seed_demo(db_session)
    user = _demo(db_session)
    by_title = {
        s.title: s
        for s in db_session.query(GameSession).filter(GameSession.user_id == user.id)
    }

    def markets(title):
        return {
            h.market
            for h in db_session.query(Holding).filter(Holding.game_session_id == by_title[title].id)
        }

    assert markets(PRIMARY_TITLE) == {"KRX", "US"}
    assert markets("US Tech Momentum") == {"US"}
    assert markets("Korea Dividend Value") == {"KRX"}
    assert db_session.query(Holding).filter(
        Holding.game_session_id == by_title[PRIMARY_TITLE].id
    ).count() >= 10


def test_inconsistent_live_prices_fall_back_to_static(db_session, monkeypatch):
    real_build = seed_service._build_active_game

    def build(db, user, spec, today, anchor):
        if anchor.live:
            raise ValueError("cash overdrawn")
        return real_build(db, user, spec, today, anchor)

    monkeypatch.setattr(seed_service, "_build_active_game", build)
    seed_demo(db_session, anchor=_live_anchor())
    user = _demo(db_session)
    sessions = db_session.query(GameSession).filter(GameSession.user_id == user.id).all()
    assert len(sessions) == 6  # the failed live attempt left nothing behind
    exchanges = db_session.query(Transaction).filter(
        Transaction.user_id == user.id, Transaction.transaction_type == "EXCHANGE",
    ).all()
    assert exchanges and all(t.price == static_anchor().exchange_rate for t in exchanges)


def test_load_market_anchor_falls_back_per_ticker(monkeypatch):
    from app.services import market_data_provider

    now = datetime(2026, 11, 30, 7, tzinfo=timezone.utc)
    yesterday = now.date() - timedelta(days=1)

    def quote(ticker, *, previous_through, deadline):
        assert previous_through == yesterday
        return {"KRW=X": (1450.0, 1430.0), "NVDA": (200.0, 190.0)}.get(ticker)

    monkeypatch.setattr(market_data_provider, "fetch_ticker_closes", quote)
    anchor = load_market_anchor(now=now)
    assert anchor.live is True
    assert anchor.exchange_rate == 1450.0
    assert anchor.previous_exchange_rate == 1430.0
    assert anchor.quotes["NVDA"] == Quote(200.0, 190.0)
    assert anchor.quotes["AAPL"] == static_anchor().quotes["AAPL"]
    assert set(seed_service.demo_tickers()) <= set(anchor.quotes)


def test_load_market_anchor_survives_provider_failure(monkeypatch):
    from app.services import market_data_provider

    monkeypatch.setattr(market_data_provider, "fetch_ticker_closes", lambda *args, **kwargs: None)
    anchor = load_market_anchor()
    assert anchor.live is False
    assert anchor.quotes == static_anchor().quotes


def test_live_equity_quotes_survive_slow_fx_and_equity_quotes(monkeypatch):
    from app.services import market_data_provider

    release_fx = Event()

    def ticker_history(ticker, **kwargs):
        if ticker in {"KRW=X", "AAPL"}:
            release_fx.wait(5)
            return None
        return (200.0, 190.0)

    monkeypatch.setattr(market_data_provider, "fetch_ticker_closes", ticker_history)
    try:
        anchor = load_market_anchor(timeout=0.25)
    finally:
        release_fx.set()

    assert anchor.live
    assert anchor.quotes["NVDA"] == Quote(200.0, 190.0)
    assert anchor.quotes["AAPL"] == static_anchor().quotes["AAPL"]
    assert anchor.exchange_rate == market_data_provider.DEFAULT_EXCHANGE_RATE
    assert anchor.previous_exchange_rate == market_data_provider.DEFAULT_EXCHANGE_RATE


def test_slow_fx_leaves_four_equity_workers_available(monkeypatch):
    from app.services import market_data_provider

    first_equities = seed_service.demo_tickers()[:4]
    equities_started = Barrier(4)
    release_fx = Event()

    def quote(ticker, **kwargs):
        if ticker == "KRW=X":
            release_fx.wait(5)
            return None
        if ticker in first_equities:
            equities_started.wait(timeout=1)
        return (200.0, 190.0)

    monkeypatch.setattr(market_data_provider, "fetch_ticker_closes", quote)
    try:
        anchor = load_market_anchor(timeout=1.5)
    finally:
        release_fx.set()

    assert all(anchor.quotes[ticker] == Quote(200.0, 190.0) for ticker in first_equities)


def test_load_market_anchor_skips_quotes_when_startup_budget_is_exhausted(monkeypatch):
    from app.services import market_data_provider

    def unexpected_fetch(*args, **kwargs):
        pytest.fail("The startup quote deadline has already passed")

    monkeypatch.setattr(market_data_provider, "fetch_ticker_closes", unexpected_fetch)
    assert load_market_anchor(deadline=0) == static_anchor()


@pytest.mark.parametrize("scale", [0.5, 2.0])
def test_budget_sizing_keeps_live_prices_across_price_levels(db_session, scale):
    seed_demo(db_session, anchor=_live_anchor(scale=scale))
    user = _demo(db_session)
    exchanges = db_session.query(Transaction).filter(
        Transaction.user_id == user.id, Transaction.transaction_type == "EXCHANGE",
    ).all()
    # The live rate (1400) was used, so the seed did not fall back to static.
    assert exchanges and all(t.price == 1400.0 for t in exchanges)
    for session in db_session.query(GameSession).filter(
        GameSession.user_id == user.id, GameSession.status == "active",
    ):
        assert session.cash_krw >= 0 and session.cash_usd >= 0
        # Most of the starting balance stays invested whatever the price level.
        value = _live_value(db_session, session, _live_anchor(scale=scale))
        cash = session.cash_krw + session.cash_usd * 1400.0
        assert cash / value < 0.5
