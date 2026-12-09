"""In-memory cache and scheduler for the Crypto Tracker module."""

from contextlib import AbstractContextManager

from core.module import Busy as Busy, StateCache, periodic_job

from . import config, twr

_cache = StateCache(
    "crypto_tracker",
    lambda: twr.compute(),
    {"computed_at": None, "as_of": None, "total_value": None, "holdings": [], "ranges": [], "stale": True, "last_error": None},
    stamp_computed_at=False,
)
_state, _refresh_lock = _cache._state, _cache._refresh_lock
get, refresh = _cache.get, _cache.refresh


def scheduler_lifespan() -> AbstractContextManager[None]:
    return periodic_job("crypto_tracker", refresh, config.REFRESH_INTERVAL_SECONDS, Busy)
