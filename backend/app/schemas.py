from typing import Annotated

from fastapi import Path, Query
from pydantic import BaseModel, Field

# Yahoo symbol shape: letters and digits, plus the dot suffix (005930.KS) and
# hyphen (BRK-B) real symbols use. yfinance interpolates the symbol into a
# request URL, so bound it here rather than at each call site. Search is
# excluded on purpose — it takes free text, not symbols.
TICKER_PATTERN = r"^[A-Za-z0-9.\-]{1,12}$"

TickerPath = Annotated[str, Path(pattern=TICKER_PATTERN)]
TickerQuery = Annotated[str, Query(pattern=TICKER_PATTERN)]

# Search takes free text (company names in Korean or English), so it has no
# pattern, but the whole string is forwarded to the provider on every call.
MAX_SEARCH_QUERY_LENGTH = 64
SearchQueryPath = Annotated[str, Path(min_length=1, max_length=MAX_SEARCH_QUERY_LENGTH)]

# Python integers are unbounded, so a floor alone lets a caller send a value with
# hundreds of digits; multiplying that by a float price raises OverflowError in
# the handler. Set far above any share count a real portfolio could hold.
MAX_TRADE_QUANTITY = 1_000_000_000
MAX_DURATION_DAYS = 3650
MAX_STARTING_KRW = 1_000_000_000_000
MAX_STARTING_USD = 1_000_000_000


# Ids and offsets reach integer columns and SQL OFFSET. A value past the column
# range is refused by the database driver, which would surface as a 500.
MAX_DB_INT = 2**31 - 1

SessionId = Annotated[int, Path(ge=1, le=MAX_DB_INT)]
# Handlers clamp a negative offset to zero, so only the top needs a bound.
PageOffset = Annotated[int, Query(le=MAX_DB_INT)]

# PostgreSQL text cannot hold a NUL byte; the driver refuses the whole statement.
NO_NUL_PATTERN = r"^[^\x00]*$"


class BuyRequest(BaseModel):
    ticker: str = Field(pattern=TICKER_PATTERN)
    quantity: int = Field(gt=0, le=MAX_TRADE_QUANTITY)


class SellRequest(BaseModel):
    ticker: str = Field(pattern=TICKER_PATTERN)
    quantity: int = Field(gt=0, le=MAX_TRADE_QUANTITY)


class ExchangeRequest(BaseModel):
    from_currency: str
    to_currency: str
    amount: float = Field(gt=0, allow_inf_nan=False)


class NewGameRequest(BaseModel):
    starting_balance_krw: float = Field(default=10_000_000, gt=0, le=MAX_STARTING_KRW, allow_inf_nan=False)
    duration_days: int = Field(default=90, gt=0, le=MAX_DURATION_DAYS)


class GameSessionCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=80, pattern=NO_NUL_PATTERN)
    duration_days: int = Field(default=90, gt=0, le=MAX_DURATION_DAYS)
    starting_balance_krw: float = Field(default=10_000_000, gt=0, le=MAX_STARTING_KRW, allow_inf_nan=False)
    starting_balance_usd: float = Field(default=0.0, ge=0, le=MAX_STARTING_USD, allow_inf_nan=False)


class GameSessionUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=80, pattern=NO_NUL_PATTERN)
    status: str | None = None
