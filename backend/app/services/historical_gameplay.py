"""Authoritative historical clock, fills, and saved runs."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import secrets

from fastapi import HTTPException
from sqlalchemy import and_, delete, func, insert, or_, select, update

from app.historical_ledger_models import historical_commands, historical_positions
from app.historical_session_models import historical_game_sessions, historical_guests
from app.history_ingestion_models import playable_windows, trading_days
from app.services.game_session_service import lock_user_for_mutation
from app.services.historical_results import amount, convert, positions, score, valuation
from app.services.historical_session_service import (
    get_historical_guest, get_owned_historical_session, guest_credential_digest,
)
from app.services.history_dataset import _cutoff, _latest, _utc
from app.services.history_service import historical_market

GAMES = historical_game_sessions
COMMANDS = historical_commands
POSITIONS = historical_positions
MAX_GAMES = 100
MAX_COMMANDS = 1500
GUEST_UNUSED_FOR = timedelta(days=30)
GUEST_PRUNE_BATCH = 50


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def prune_unused_guests(db):
    """Delete a few old guests that were never claimed and own no game.

    Games reference their guest with ON DELETE CASCADE, and starting a game
    locks the guest row first. So the rows are locked here, skipping any a
    player is using, and only then checked for games in a second statement,
    which sees every game committed before the lock was granted.
    """
    cutoff = datetime.now(timezone.utc) - GUEST_UNUSED_FOR
    owns_game = select(GAMES.c.id).where(GAMES.c.guest_id == historical_guests.c.id).exists()
    unused = (historical_guests.c.claimed_user_id.is_(None), historical_guests.c.created_at < cutoff, ~owns_game)
    locked = db.execute(
        select(historical_guests.c.id).where(*unused).order_by(historical_guests.c.id)
        .limit(GUEST_PRUNE_BATCH).with_for_update(skip_locked=True, of=historical_guests)
    ).scalars().all()
    if locked:
        db.execute(delete(historical_guests).where(historical_guests.c.id.in_(locked), *unused))


def make_guest(db):
    # Pruning here keeps the table bounded by its own growth, and does nothing
    # while no window is promoted, because the route refuses before this.
    prune_unused_guests(db)
    credential = secrets.token_urlsafe(32)
    db.execute(insert(historical_guests).values(credential_digest=guest_credential_digest(credential)))
    db.commit()
    return credential


def lock_owner(db, owner):
    if owner.user_id is not None:
        lock_user_for_mutation(db, owner.user_id)
        return
    guest = db.execute(select(historical_guests).where(
        historical_guests.c.id == owner.guest_id
    ).with_for_update()).mappings().first()
    if guest is None or guest["claimed_user_id"] is not None:
        raise HTTPException(status_code=401, detail="Guest saves are unavailable")


def claim(db, user_id, credential):
    lock_user_for_mutation(db, user_id)
    guest = get_historical_guest(db, credential, for_update=True)
    if guest["claimed_user_id"] == user_id:
        return
    if guest["claimed_user_id"] is not None:
        raise HTTPException(status_code=409, detail="Guest saves were transferred")
    changed = db.execute(update(historical_guests).where(
        historical_guests.c.id == guest["id"], historical_guests.c.claimed_user_id.is_(None),
    ).values(claimed_user_id=user_id)).rowcount
    if not changed:
        current = db.execute(select(historical_guests.c.claimed_user_id).where(
            historical_guests.c.id == guest["id"]
        )).scalar_one()
        if current == user_id:
            return
        raise HTTPException(status_code=409, detail="Guest saves were transferred")
    db.execute(update(GAMES).where(GAMES.c.guest_id == guest["id"]).values(
        guest_id=None, user_id=user_id, version=GAMES.c.version + 1,
    ))
    db.commit()


def windows(db):
    rows = db.execute(select(playable_windows).where(
        playable_windows.c.status == "promoted"
    ).order_by(playable_windows.c.start_date.desc(), playable_windows.c.id.desc())).mappings()
    return [{key: row[key] for key in ("id", "market", "currency", "start_date", "end_date")} for row in rows]


def calendar(market, lo, hi):
    if hi < lo:
        return []
    hours = market.spec.bar_availability_hours
    rows = market.db.execute(select(trading_days).where(
        or_(*(and_(trading_days.c.venue == venue, trading_days.c.provider == market.spec.calendars[venue])
            for venue in market.spec.venues)),
        trading_days.c.session_date.between(lo, hi),
        trading_days.c.id <= market.pins["trading_days"],
        trading_days.c.available_at <= _cutoff(hi, hours),
    ))
    known = _latest(
        (row for row in rows if _utc(row.available_at) <= _cutoff(row.session_date, hours)),
        lambda row: (row.venue, row.session_date, row.provider),
    )
    return sorted({row.session_date for row in known.values() if row.is_open})


def create_game(db, owner, body):
    lock_owner(db, owner)
    count = db.execute(select(func.count()).select_from(GAMES).where(owner.session_filter())).scalar_one()
    if count >= MAX_GAMES:
        raise HTTPException(status_code=409, detail="Delete an existing game before starting another")
    window = db.execute(select(playable_windows).where(
        playable_windows.c.id == body.window_id,
        playable_windows.c.status == "promoted",
    )).mappings().first()
    if window is None:
        raise HTTPException(status_code=404, detail="Playable window not found")
    low, high = window["start_date"], window["end_date"]
    market = historical_market(db, {"dataset_version": window["id"], "sim_date": high, "blind": False})
    days = calendar(market, low, high)
    possible = days[:-1]
    if body.start_date is not None:
        if body.start_date < low:
            raise HTTPException(status_code=422, detail="Start is outside the playable window")
        possible = [day for day in possible if day >= body.start_date]
    if not possible:
        raise HTTPException(status_code=422, detail="No playable dates for this start")
    scenario = body.scenario_id
    if body.daily:
        daily_date = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        scenario = f"daily-{daily_date}"
        existing = db.execute(select(GAMES.c.id).where(
            owner.session_filter(), GAMES.c.scenario_id == scenario,
            GAMES.c.dataset_version == window["id"],
        ).order_by(GAMES.c.id).limit(1)).scalar_one_or_none()
        if existing is not None:
            return existing
        seed = int(hashlib.sha256(f"{window['id']}:{daily_date}".encode()).hexdigest(), 16)
        start = possible[seed % len(possible)]
    else:
        start = secrets.choice(possible) if body.random else possible[0]
    planned = start + timedelta(days=body.duration_days)
    end = max((day for day in days if start < day <= planned), default=days[days.index(start) + 1])
    cash = amount(body.starting_cash)
    currency = window["currency"]
    low_cash, high_cash = (1_000_000, 1_000_000_000) if currency == "KRW" else (1_000, 1_000_000)
    if not low_cash <= cash <= high_cash:
        raise HTTPException(status_code=422, detail="Starting cash is outside the supported range")
    game_id = db.execute(insert(GAMES).values(
        user_id=owner.user_id, guest_id=owner.guest_id,
        dataset_version=window["id"], title=body.title, market=window["market"], currency=currency,
        scenario_id=scenario, sim_start=start, sim_date=start, sim_end=end,
        starting_cash=cash, cash=cash, frozen_fx_cash=cash,
        blind=body.blind, god_mode=body.god_mode, god_used=body.god_mode,
    )).inserted_primary_key[0]
    db.commit()
    return game_id


def public_game(game):
    blind = game["blind"] and game["status"] == "active"
    return {
        "id": game["id"], "title": game["title"], "status": game["status"],
        "market": game["market"], "currency": game["currency"], "cash": game["cash"],
        "starting_cash": game["starting_cash"], "blind": game["blind"],
        "god_mode": game["god_mode"], "god_used": game["god_used"], "version": game["version"],
        "start": None if blind else game["sim_start"], "date": None if blind else game["sim_date"],
        "end": None if blind else game["sim_end"], "scenario_id": None if blind else game["scenario_id"],
        "elapsed_days": (game["sim_date"] - game["sim_start"]).days,
        "duration_days": (game["sim_end"] - game["sim_start"]).days,
        "result": json.loads(game["result"]) if game["result"] else None,
    }


def command_history(db, game_id):
    return db.execute(select(COMMANDS).where(COMMANDS.c.session_id == game_id)
                      .order_by(COMMANDS.c.id)).mappings().all()


def active_data(market, *, include_movers=True):
    game = market.session
    receipts = command_history(market.db, game["id"])
    past = [json.loads(row["receipt"]) for row in receipts if row["kind"] in {"buy", "sell"}]
    trades = [
        {**trade, "date": market.label_date(row["sim_date"])}
        for row, trade in zip((r for r in receipts if r["kind"] in {"buy", "sell"}), past)
    ]
    if market.blind:
        for trade in trades:
            trade.pop("venue", None)
    value, _, holdings = valuation(market)
    days = calendar(market, game["sim_start"], market.day)
    performance = score(market, days=len(days), traded=bool(trades))
    points = {}
    for row in receipts:
        day = row["sim_date"]
        if row["kind"] == "god-jump":
            points = {point_day: point for point_day, point in points.items() if point_day <= day}
        if row["kind"] in {"advance", "god-jump", "god-cash"}:
            points[day] = {"date": market.label_date(day), **json.loads(row["receipt"])}
    movers = []
    if include_movers:
        universe = market.universe()
        quotes = market.quotes(universe)
        movers = [{**market.public_asset(asset), **quotes[asset["instrument_id"]]} for asset in universe
                  if quotes.get(asset["instrument_id"], {}).get("change") not in (None, 0)]
        movers.sort(key=lambda row: row["change"], reverse=True)
    return {
        "movers": {
            "up": [row for row in movers if row["change"] > 0][:3],
            "down": [row for row in reversed(movers) if row["change"] < 0][:3],
        },
        "holdings": holdings, "trades": trades, "value": value,
        "performance": performance, "points": list(points.values()),
    }


def share_count(exact):
    return Decimal(exact.numerator) / exact.denominator


def position_shares(position):
    return Fraction(position["share_ratio"] or position["quantity"])


def position_values(exact):
    return {"quantity": share_count(exact), "share_ratio": str(exact)}


def trade(market, command):
    game, db = market.session, market.db
    asset = market.asset(command.symbol, command.venue)
    instrument_id = asset["instrument_id"]
    if not market.is_open(asset["venue"]) or market.suspended(instrument_id):
        raise HTTPException(status_code=409, detail="The instrument is not trading on this date")
    row = next(iter(market.bars(instrument_id, market.day)), None)
    if row is None:
        raise HTTPException(status_code=409, detail="No validated close is available")
    # The fill consumes only FX observable when this dated close became available.
    fill_at = row.available_at
    if fill_at.tzinfo is None:
        fill_at = fill_at.replace(tzinfo=timezone.utc)
    base = game["currency"]
    actual_unit = convert(row.close, row.currency, base, market.rate(fill_at=fill_at))
    start_market = replace(market, day=game["sim_start"])
    frozen_unit = convert(row.close, row.currency, base, start_market.rate())
    if actual_unit is None:
        raise HTTPException(status_code=409, detail="Exchange rate unavailable at fill time")
    position_filter = (POSITIONS.c.session_id == game["id"], POSITIONS.c.instrument_id == instrument_id)
    holding = db.execute(select(POSITIONS).where(*position_filter)).mappings().first()
    held = position_shares(holding) if holding else Fraction(0)
    cost = holding["cost"] if holding else Decimal(0)
    quantity = held if command.close_all else Fraction(command.quantity)
    if quantity <= 0:
        raise HTTPException(status_code=409, detail="Insufficient shares")
    units = share_count(quantity)
    total = amount(actual_unit * units)
    if command.kind == "buy":
        if total > game["cash"]:
            raise HTTPException(status_code=409, detail="Insufficient cash")
        if holding:
            db.execute(update(POSITIONS).where(*position_filter).values(
                **position_values(held + quantity), cost=cost + total,
            ))
        else:
            db.execute(insert(POSITIONS).values(
                session_id=game["id"], instrument_id=instrument_id, currency=row.currency,
                venue=asset["venue"], **position_values(quantity), cost=total,
            ))
        change, realized = -total, None
    else:
        if held < quantity:
            raise HTTPException(status_code=409, detail="Insufficient shares")
        if held == quantity:
            db.execute(delete(POSITIONS).where(*position_filter))
        else:
            db.execute(update(POSITIONS).where(*position_filter).values(
                **position_values(held - quantity), cost=amount(cost * share_count((held - quantity) / held)),
            ))
        change, realized = total, amount(total - cost * share_count(quantity / held))
    frozen = game["frozen_fx_cash"]
    if frozen is not None and frozen_unit is not None:
        frozen = amount(frozen + (units * frozen_unit if change > 0 else -units * frozen_unit))
    else:
        frozen = None
    return {"cash": game["cash"] + change, "frozen_fx_cash": frozen}, {
        "kind": command.kind, "symbol": asset["symbol"], "name": asset["name"],
        "venue": None if market.blind else asset["venue"],
        "quantity": units, "unit_price": row.close, "unit_currency": row.currency,
        "total": total, "realized": realized,
    }


def apply_splits(market, target):
    game_id = market.session["id"]
    held = {position["instrument_id"]: position for position in positions(market)}
    if not held:
        return
    rewinding = target < market.day
    first, last = sorted((market.day, target))
    splits = market.splits(held, first, last)
    if rewinding:
        splits.reverse()
    quantities = {instrument_id: position_shares(row) for instrument_id, row in held.items()}
    for row in splits:
        factor = Fraction(row.numerator, row.denominator)
        quantities[row.instrument_id] *= 1 / factor if rewinding else factor
    for instrument_id, quantity in quantities.items():
        if quantity != position_shares(held[instrument_id]):
            market.db.execute(update(POSITIONS).where(
                POSITIONS.c.session_id == game_id, POSITIONS.c.instrument_id == instrument_id,
            ).values(**position_values(quantity)))


def advance(market, command):
    game = market.session
    days = calendar(market, market.day + timedelta(days=1), game["sim_end"])
    if not days:
        raise HTTPException(status_code=409, detail="No later game date is available")
    if command.step == "end":
        target = days[-1]
    else:
        horizon = market.day + timedelta(days={"day": 1, "week": 7, "month": 30}[command.step])
        target = next((day for day in days if day >= horizon), days[-1])
    return move_clock(market, target)


def move_clock(market, target):
    apply_splits(market, target)
    next_market = replace(market, day=target)
    value, _, _ = valuation(next_market)
    return {"sim_date": target}, {"value": value}


def god_tool(market, command):
    game = market.session
    if not game["god_mode"] or not game["god_used"] or game["blind"]:
        raise HTTPException(status_code=403, detail="God Mode is required for this command")
    if command.kind == "god-cash":
        changes = {"cash": amount(command.cash), "frozen_fx_cash": None}
        next_market = replace(market, session={**game, **changes})
        value, _, _ = valuation(next_market)
        return changes, {"value": value}
    if not game["sim_start"] <= command.date <= game["sim_end"]:
        raise HTTPException(status_code=422, detail="Choose a date inside the game")
    days = calendar(market, command.date, game["sim_end"])
    if not days:
        raise HTTPException(status_code=422, detail="No trading day is available after this date")
    return move_clock(market, days[0])


def execute(db, owner, game_id, command, key):
    lock_owner(db, owner)
    game = get_owned_historical_session(db, owner, game_id, for_update=True)
    payload = command.model_dump()
    if payload.get("close_all") is False:
        del payload["close_all"]
    digest = hashlib.sha256(packed(payload).encode()).hexdigest()
    existing = db.execute(select(COMMANDS.c.request_digest).where(
        COMMANDS.c.session_id == game_id, COMMANDS.c.key == key,
    )).scalar_one_or_none()
    if existing is not None:
        if existing != digest:
            raise HTTPException(status_code=409, detail="Idempotency key reused for a different command")
        return game
    if game["version"] != command.version:
        raise HTTPException(status_code=409, detail="Game changed. Reload before retrying")
    if command.kind == "archive" and game["status"] == "completed":
        changes, receipt = {"status": "archived"}, {}
    elif game["status"] != "active":
        raise HTTPException(status_code=409, detail="This game has ended")
    else:
        count = db.execute(select(func.count()).select_from(COMMANDS).where(
            COMMANDS.c.session_id == game_id
        )).scalar_one()
        if count >= MAX_COMMANDS and command.kind != "finish":
            raise HTTPException(status_code=409, detail="Command limit reached. Finish the run to save a result")
        market = historical_market(db, game)
        if command.kind in {"buy", "sell"}:
            changes, receipt = trade(market, command)
        elif command.kind == "advance":
            changes, receipt = advance(market, command)
        elif command.kind == "god":
            if game["blind"]:
                raise HTTPException(status_code=409, detail="God Mode cannot be enabled during a blind run")
            changes, receipt = {"god_mode": command.enabled, "god_used": game["god_used"] or command.enabled}, {}
        elif command.kind in {"god-cash", "god-jump"}:
            changes, receipt = god_tool(market, command)
        elif command.kind == "finish":
            stats = active_data(replace(market, session={**game, "status": "completed"}), include_movers=False)
            result = {
                **stats["performance"], "points": stats["points"], "ending_holdings": stats["holdings"],
            }
            changes, receipt = {
                "completed_at": datetime.now(timezone.utc), "status": "completed", "result": packed(result),
            }, {}
        else:
            raise HTTPException(status_code=409, detail="Finish the game before archiving it")

    updated = db.execute(update(GAMES).where(
        GAMES.c.id == game_id, GAMES.c.version == command.version, owner.session_filter(),
    ).values(**changes, version=GAMES.c.version + 1).returning(GAMES)).mappings().first()
    if updated is None:
        raise HTTPException(status_code=409, detail="Game changed. Reload before retrying")
    db.execute(insert(COMMANDS).values(
        session_id=game_id, key=key, request_digest=digest, kind=command.kind,
        sim_date=updated["sim_date"], receipt=packed(receipt),
    ))
    db.commit()
    return updated


def delete_game(db, owner, game_id):
    lock_owner(db, owner)
    get_owned_historical_session(db, owner, game_id, for_update=True)
    db.execute(delete(COMMANDS).where(COMMANDS.c.session_id == game_id))
    db.execute(delete(POSITIONS).where(POSITIONS.c.session_id == game_id))
    db.execute(delete(GAMES).where(GAMES.c.id == game_id, owner.session_filter()))
    db.commit()
