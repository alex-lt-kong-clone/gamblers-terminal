"""Display-only daily bars for the price/volume panels: Yahoo's split-adjusted
series, re-fetched each scheduled tick and kept in memory, never stored."""

import logging
from datetime import date, timedelta

import pandas as pd

from . import fetcher, storage

logger = logging.getLogger(__name__)
_bars: dict[str, pd.DataFrame] = {}


def refresh(tickers: list[str], db_path: str) -> None:
    """On failure a ticker keeps its last good frame."""
    for t in tickers:
        try:
            if first := storage.earliest_value_date(db_path, t, "date"):
                start = date.fromisoformat(first) - timedelta(days=7)
                _bars[t] = fetcher.fetch_daily_bars(t, start.isoformat())
        except Exception as e:
            logger.warning("Could not fetch daily bars for %s: %s", t, e)
