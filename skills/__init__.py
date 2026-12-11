"""Load optional legacy dependencies only when their exported capability is used."""
from importlib import import_module

_MODULES = {
    'fetch_historical_data': 'data_fetcher',
    'get_current_price': 'data_fetcher',
    'calculate_technical_indicators': 'indicators',
    'analyze_price_action': 'analyzer',
    'generate_trading_signal': 'analyzer',
    'search_finance_books': 'book_knowledge',
    'search_financial_web': 'web_sources',
    'fetch_financial_source_url': 'web_sources',
}
__all__ = list(_MODULES)


def __getattr__(name):
    if name not in _MODULES:
        raise AttributeError(name)
    value = getattr(import_module('.' + _MODULES[name], __name__), name)
    globals()[name] = value
    return value
