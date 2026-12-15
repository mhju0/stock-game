from app.services import market_data_provider


def get_exchange_rate() -> float:
    return market_data_provider.get_exchange_rate()
