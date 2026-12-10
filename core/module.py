"""The interface every plugin under modules/ exposes as a `MODULE` constant.

The host (core/main.py) discovers these, mounts each router at /<slug>, mounts
its static dir, and enters its `lifespan` for the life of the app. Everything
else — data, schedulers, templates — stays private to the module.
"""

import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter
from fastapi.templating import Jinja2Templates

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Module:
    slug: str                 # URL segment, e.g. "pe-monitor"
    name: str                 # display name, e.g. "P/E Monitor"
    description: str          # one-line landing-card text
    router: APIRouter         # included at prefix=/<slug>, tags=[name]
    order: int = 100          # lower sorts earlier on the landing page
    icon: str | None = None
    static_dir: str | None = None   # abs path mounted at /<slug>/static
    static_name: str | None = None  # url_for name (match the template)
    # Resource setup (e.g. create/migrate the DB). Entered on every instance.
    lifespan: Callable[[], AbstractContextManager[None]] | None = None
    # Background jobs. Skipped when the host runs with enable_schedulers=false,
    # so replicas still initialise but jobs run on exactly one instance.
    scheduler: Callable[[], AbstractContextManager[None]] | None = None


def make_templates(module_file: str | None = None) -> Jinja2Templates:
    core = Path(__file__).resolve().parent / "templates"
    dirs = [Path(module_file).resolve().parent / "templates", core] if module_file else [core]
    return Jinja2Templates(directory=dirs)


@contextmanager
def periodic_job(
    name: str,
    fn: Callable[[], object],
    interval_seconds: float,
    busy: type[Exception] | None = None,
) -> Iterator[None]:
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            try:
                fn()
            except Exception as exc:
                if not (busy and isinstance(exc, busy)):
                    logger.error("%s: scheduled refresh failed (%s)", name, exc)
            stop.wait(interval_seconds)

    threading.Thread(target=loop, name=f"periodic-{name}", daemon=True).start()
    try:
        yield
    finally:
        stop.set()


class Busy(Exception):
    """A refresh is already in progress."""


class StateCache:
    """Thread-safe, single-flight in-memory cache that keeps last-good data on error."""

    def __init__(
        self,
        name: str,
        compute: Callable[[], dict[str, object]],
        initial: dict[str, object],
        *,
        stamp_computed_at: bool = True,
    ) -> None:
        self._name = name
        self._compute = compute
        self._stamp = stamp_computed_at
        self._log = logging.getLogger(f"modules.{name}.cache")
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._state: dict[str, object] = dict(initial)

    def get(self) -> dict[str, object]:
        with self._lock:
            return dict(self._state)

    def refresh(self) -> dict[str, object]:
        if not self._refresh_lock.acquire(blocking=False):
            raise Busy()
        try:
            result = self._compute()
            extra: dict[str, object] = {"stale": False, "last_error": None}
            if self._stamp:
                extra["computed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            with self._lock:
                self._state.update(result, **extra)
                return dict(self._state)
        except Exception as e:
            self._log.warning("%s: refresh failed (%s)", self._name, e)
            with self._lock:
                self._state.update(stale=True, last_error=f"refresh failed: {e}")
                return dict(self._state)
        finally:
            self._refresh_lock.release()
