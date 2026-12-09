from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

import modules.pe_monitor.scheduler as sched


def test_pe_monitor_refresh_409_when_busy(make_app: Callable[..., FastAPI]) -> None:
    c = TestClient(make_app())
    sched._snapshot_lock.acquire()
    try:
        assert c.post("/pe-monitor/api/refresh").status_code == 409
    finally:
        sched._snapshot_lock.release()
