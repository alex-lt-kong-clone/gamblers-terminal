"""In-memory cache and scheduler for the Margin Debt module."""

import logging
import threading
from contextlib import AbstractContextManager
from datetime import datetime, timezone

from core.module import periodic_job

from . import config, core

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_refresh_lock = threading.Lock()
_state: dict[str, object] = {
    "computed_at": None,
    "as_of": None,
    "rows": [],
    "latest": None,
    "record": False,
    "rollover_at": None,
    "stale": False,
    "last_error": None,
}


class Busy(Exception):
    """A refresh is already in progress."""


def get() -> dict[str, object]:
    with _lock:
        return dict(_state)


def refresh() -> dict[str, object]:
    if not _refresh_lock.acquire(blocking=False):
        raise Busy()
    try:
        result = core.compute()
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with _lock:
            _state.update(result, computed_at=ts, stale=False, last_error=None)
            return dict(_state)
    except Exception as e:
        logger.warning("margin_debt: refresh failed (%s)", e)
        with _lock:
            _state.update(stale=True, last_error=f"refresh failed: {e}")
            return dict(_state)
    finally:
        _refresh_lock.release()


def scheduler_lifespan() -> AbstractContextManager[None]:
    return periodic_job("margin_debt", refresh, config.REFRESH_INTERVAL_SECONDS, Busy)
