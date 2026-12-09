"""In-memory cache and scheduler for the CFTC COT module."""

from contextlib import AbstractContextManager

from core.module import Busy as Busy, StateCache, periodic_job

from . import config, core

_cache = StateCache(
    "cot",
    lambda: core.compute(),
    {"computed_at": None, "as_of": None, "markets": {}, "latest": None, "stale": False, "last_error": None},
)
_state, _refresh_lock = _cache._state, _cache._refresh_lock
get, refresh = _cache.get, _cache.refresh


def scheduler_lifespan() -> AbstractContextManager[None]:
    return periodic_job("cot", refresh, config.REFRESH_INTERVAL_SECONDS, Busy)
