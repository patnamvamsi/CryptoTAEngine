from datetime import date, datetime

import pytest

pytestmark = pytest.mark.integration


def test_at_02_7_nifty_daily_closes():
    from data.providers.index_provider import fetch_index_daily

    series = fetch_index_daily("NIFTY 50", date(2024, 1, 1), date(2025, 12, 31))
    assert len(series) >= 250
    assert not series.isna().any()


def test_at_02_8_btc_1h_2019():
    from data.providers.shared_timescale_provider import SharedTimescaleProvider
    from market.bars import BarRequest, load_bars

    provider = SharedTimescaleProvider()
    start, end = datetime(2019, 1, 1), datetime(2020, 1, 1)
    assert provider.assess_coverage("binance", "BTCUSDT", start, end).coverage >= 0.95
    bars = load_bars(BarRequest("binance", "BTCUSDT", "1h", start, end), provider)
    assert bars.index.is_monotonic_increasing and bars.index.is_unique
