from dotenv import load_dotenv
load_dotenv()

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import asyncio
import fcntl
import threading
import time
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.middleware.body_limit import RequestBodyLimitMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from app.database import engine, SessionLocal, get_db
from app import models
from app.auth import DEMO_USERNAME
from app.routes.auth import router as auth_router
from app.routes.trading import router as trading_router
from app.routes.portfolio import router as portfolio_router
from app.routes.watchlist import router as watchlist_router
from app.routes.admin import router as admin_router
from app.routes.analytics import router as analytics_router
from app.routes.game import router as game_router
from app.routes.history import router as history_router
from app.routes.historical_games import router as historical_games_router
from app.routes.users import router as users_router
from app.routes.stocks import router as stocks_router
from app.services.market_data_provider import ExchangeRateUnavailable, preload_market_library
from app.services.snapshot_service import run_snapshot_batch
from app.services.seed_service import load_market_anchor, seed_demo

import logging
import os

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _init_db_with_retry(attempts: int = 3, delay: float = 5.0) -> None:
    """Create tables at startup, retrying briefly so a momentarily unreachable
    DB (paused Supabase, transient SSL blip) doesn't crash-loop the worker at
    boot. Production tables already exist, so this is a no-op there."""
    last_err = None
    for attempt in range(1, attempts + 1):
        try:
            models.Base.metadata.create_all(bind=engine)
            return
        except Exception as e:  # pragma: no cover - exercised only on DB outage
            last_err = e
            logger.warning("DB init attempt %d/%d failed: %s", attempt, attempts, e)
            if attempt < attempts:
                time.sleep(delay)
    logger.critical("Database unreachable after %d attempts: %s", attempts, last_err)
    raise last_err


DEV_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:3000",
]


def resolve_allowed_origins(env) -> list[str]:
    """CORS origins for this environment.

    Production sets FRONTEND_URL through Render (render.yaml declares it
    sync:false); its absence selects the documented local-development origins.
    Keeping those dev-server origins out of the deployed allowlist stops a page
    on a developer's own machine from calling production.
    """
    frontend_url = env.get("FRONTEND_URL")
    if frontend_url:
        return [frontend_url]
    return list(DEV_ORIGINS)


ALLOWED_ORIGINS = resolve_allowed_origins(os.environ)

# Leave time to write the demo seed and complete startup before Gunicorn's
# 30-second worker timeout, even when database initialization retries.
STARTUP_QUOTE_DEADLINE_SECONDS = 22


async def snapshot_loop():
    while True:
        await asyncio.sleep(3600)
        # Run the entire snapshot batch in a thread so yfinance
        # HTTP calls don't block the FastAPI event loop
        def _take_all_snapshots():
            db = SessionLocal()
            try:
                run_snapshot_batch(db)
            finally:
                db.close()

        try:
            await asyncio.to_thread(_take_all_snapshots)
        except Exception:
            logger.exception("Snapshot batch failed; retrying on the next scheduled run")


@asynccontextmanager
async def lifespan(app: FastAPI):
    quote_deadline = time.monotonic() + STARTUP_QUOTE_DEADLINE_SECONDS
    # Create tables at startup (with retry) instead of at import time, so a
    # brief DB outage doesn't crash the worker before it can even boot.
    _init_db_with_retry()

    # Bootstrap a new database without overwriting the maintained demo on restart.
    db = SessionLocal()
    try:
        if not db.query(models.User.id).filter_by(username=DEMO_USERNAME).first():
            seed_time = datetime.now(timezone.utc)
            anchor = load_market_anchor(now=seed_time, deadline=quote_deadline)
            seed_demo(db, now=seed_time, anchor=anchor, reset_existing=False)
    except Exception as e:
        logger.warning("Demo seed skipped: %s", e)
    finally:
        db.close()

    # Under multi-worker deployments (gunicorn -w N) each worker process runs
    # this lifespan independently. Gate all background tasks to a single worker
    # via a non-blocking exclusive flock; other workers skip silently.
    _lock_fd = None
    is_scheduler = False
    try:
        _lock_fd = open("/tmp/stock_game_scheduler.lock", "w")
        fcntl.flock(_lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        is_scheduler = True
    except OSError:
        if _lock_fd:
            _lock_fd.close()
            _lock_fd = None

    threading.Thread(target=preload_market_library, name="preload-market-library", daemon=True).start()

    snapshot_task = asyncio.create_task(snapshot_loop()) if is_scheduler else None

    yield

    if snapshot_task:
        snapshot_task.cancel()
    if _lock_fd:
        fcntl.flock(_lock_fd, fcntl.LOCK_UN)
        _lock_fd.close()


def resolve_doc_urls(env) -> dict:
    """Interactive docs enumerate every route, including /admin/*.

    Serve them only where ENABLE_DEV_TOOLS already marks a developer
    environment, matching the gate app/routes/admin.py uses. Fails closed on an
    absent or unexpected value.
    """
    if env.get("ENABLE_DEV_TOOLS", "").lower() == "true":
        return {
            "docs_url": "/docs",
            "redoc_url": "/redoc",
            "openapi_url": "/openapi.json",
        }
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


app = FastAPI(
    title="Stock Game API",
    version="2.0.0",
    lifespan=lifespan,
    **resolve_doc_urls(os.environ),
)

MAX_REQUEST_BODY_BYTES = 64 * 1024
app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_REQUEST_BODY_BYTES)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    # The API authenticates with a Bearer header from localStorage, never a
    # cookie, so credentialed cross-origin requests need no sanction.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Registered after CORS so it is the outermost layer and stamps every response,
# including preflights and error paths. Browsers ignore HSTS delivered over
# plain HTTP (RFC 6797 s8.1), so it is inert in local dev and needs no env gate.
SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def _with_security_headers(response):
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


@app.middleware("http")
async def add_security_headers(request, call_next):
    return _with_security_headers(await call_next(request))


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    """An unhandled error is answered by Starlette's outermost layer, outside
    the middleware above, so the same headers are set here. The body matches
    Starlette's default, and the error is still raised for the server log."""
    return _with_security_headers(PlainTextResponse("Internal Server Error", status_code=500))


@app.exception_handler(ExchangeRateUnavailable)
async def exchange_rate_unavailable(request: Request, exc: ExchangeRateUnavailable):
    return JSONResponse(status_code=503, content={"detail": "Exchange rate temporarily unavailable"})


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError):
    """Report where and why a request failed validation, without echoing the
    value back.

    The default body includes the rejected input, and Starlette renders JSON
    with allow_nan=False, so a non-finite float made the 422 itself
    unserialisable and produced a 500 instead.
    """
    detail = [
        {"type": error.get("type"), "loc": error.get("loc"), "msg": error.get("msg")}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": detail})


app.include_router(auth_router)
app.include_router(users_router)
app.include_router(stocks_router)
app.include_router(trading_router)
app.include_router(portfolio_router)
app.include_router(watchlist_router)
app.include_router(admin_router)
app.include_router(analytics_router)
app.include_router(game_router)
app.include_router(history_router)
app.include_router(historical_games_router)


@app.get("/")
def root():
    return {"message": "Stock Game API is running"}


@app.get("/health/db")
def health_db(db: Session = Depends(get_db)):
    """Readiness + keep-alive probe: runs a real query so an external cron can
    wake Render and keep Supabase from pausing in one call."""
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok"}
    except Exception as e:
        logger.warning("DB health check failed: %s", e)
        raise HTTPException(status_code=503, detail="database unavailable")
