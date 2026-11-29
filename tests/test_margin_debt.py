import io
import json
import logging
import zipfile
from collections.abc import Callable, Iterator
from types import SimpleNamespace

import openpyxl
import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.margin_debt import cache, config, core


def _months(n: int, start_year: int = 2000) -> list[str]:
    return [f"{start_year + i // 12:04d}-{i % 12 + 1:02d}" for i in range(n)]


def _xlsx(rows: list[tuple[object, ...]], header: tuple[object, ...] = core.HEADER) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(list(header))
    for row in rows:
        ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _valid_rows(n: int = core.MIN_ROWS) -> list[tuple[object, ...]]:
    return [(m, 100.0 + i, 40.0, None if i == 0 else 10.0) for i, m in enumerate(_months(n))]


def test_parse_finra_sorts_and_sums_credits() -> None:
    rows = list(reversed(_valid_rows()))
    parsed = core.parse_finra(_xlsx(rows))
    assert len(parsed) == core.MIN_ROWS
    assert parsed[0] == ("2000-01", 100.0, 40.0)
    assert parsed[1] == ("2000-02", 101.0, 50.0)


@pytest.mark.parametrize(
    "payload, error",
    [
        pytest.param(_xlsx(_valid_rows(), header=("Wrong", "B", "C", "D")), "header", id="bad-header"),
        pytest.param(_xlsx(_valid_rows(10)), "at least", id="too-few-rows"),
        pytest.param(b"<html>not an xlsx</html>", "not a zip", id="html-bytes"),
        pytest.param(_xlsx([("2000-13", 100.0, 40.0, 10.0), *_valid_rows()[1:]]), "bad FINRA row", id="bad-month"),
        pytest.param(_xlsx([*_valid_rows()[:-1], ("２０２４-12", 1.0, 1.0, 1.0)]), "bad FINRA row", id="non-ascii-month"),
        pytest.param(_xlsx([("2000-01", None, 40.0, 10.0), *_valid_rows()[1:]]), "bad FINRA row", id="empty-debit"),
        pytest.param(_xlsx([("2000-01", 100.0, "nan", 10.0), *_valid_rows()[1:]]), "bad FINRA row", id="nan-text"),
        pytest.param(_xlsx([("2000-01", True, 40.0, 10.0), *_valid_rows()[1:]]), "bad FINRA row", id="bool"),
        pytest.param(_xlsx([*_valid_rows(core.MIN_ROWS + 1)[:10], *_valid_rows(core.MIN_ROWS + 1)[11:]]), "contiguous", id="gap"),
        pytest.param(_xlsx([_valid_rows()[0], *_valid_rows()]), "contiguous", id="duplicate"),
    ],
)
def test_parse_finra_rejects_invalid_inputs(payload: bytes, error: str) -> None:
    with pytest.raises((ValueError, zipfile.BadZipFile), match=error):
        core.parse_finra(payload)


def test_fetch_spx_drops_nan_inf_and_nonpositive(monkeypatch: pytest.MonkeyPatch) -> None:
    idx = pd.to_datetime(["2024-01-01", "2024-02-01", "2024-03-01", "2024-04-01", "2024-05-01"])
    df = pd.DataFrame({"Close": [5000.0, float("nan"), float("inf"), 0.0, -10.0]}, index=idx)
    monkeypatch.setattr(
        "modules.margin_debt.core.yf.Ticker",
        lambda _t: SimpleNamespace(history=lambda **_kw: df),
    )
    assert core.fetch_spx() == {"2024-01": 5000.0}


def test_derive_metrics_and_missing_spx() -> None:
    months = _months(14)
    finra = [(m, 100.0 if i < 12 else 120.0, 60.0) for i, m in enumerate(months)]
    spx = {months[1]: 200.0, months[13]: 250.0}
    out = core.derive(finra, spx)
    assert all(r["debit_yoy"] is None and r["regime"] is None for r in out[:12])
    assert out[0]["spx"] is None and out[0]["debit_per_spx"] is None
    assert out[1]["debit_per_spx"] == pytest.approx(100.0)
    assert out[12]["net_credit"] == pytest.approx(-60.0)
    assert out[12]["debit_yoy"] == pytest.approx(0.20)
    assert out[12]["spx_yoy"] is None
    assert out[12]["regime"] == "Expanding"
    assert out[13]["spx_yoy"] == pytest.approx(0.25)
    assert out[13]["debit_per_spx"] == pytest.approx(100.0 * (120.0 / 250.0) / (100.0 / 200.0))


def test_derive_hot_base_effect_and_rollover() -> None:
    months = _months(28)
    debits = [100.0] * 12 + [150.0, 130.0] + [80.0] * 12 + [120.0, 100.0]
    finra = [(m, d, 50.0) for m, d in zip(months, debits, strict=True)]
    out = core.derive(finra, {})
    assert out[12]["hot"] is True and out[12]["regime"] == "Hot"
    assert out[13]["rollover"] is True and out[13]["regime"] == "Rollover"
    assert out[26]["debit_yoy"] == pytest.approx(0.50)
    assert out[26]["hot"] is False and out[26]["regime"] == "Expanding"
    assert out[27]["rollover"] is False and out[27]["regime"] == "Expanding"


def test_summary_rollover_at_window() -> None:
    months = _months(25)
    debits = [100.0] * 12 + [150.0] + [200.0] + [160.0] * 11
    out = core.derive([(m, d, 50.0) for m, d in zip(months, debits, strict=True)], {})
    s = core.summary(out)
    assert s["as_of"] == months[-1]
    assert s["record"] is False
    assert s["rollover_at"] == pytest.approx(0.90 * 160.0)

    out_cold = core.derive([(m, 100.0, 50.0) for m in _months(14)], {})
    assert core.summary(out_cold)["rollover_at"] is None


@pytest.fixture
def restore_state() -> Iterator[None]:
    snap = dict(cache._state)
    yield
    cache._state.clear()
    cache._state.update(snap)


def test_cache_refresh_keeps_last_good_on_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    restore_state: None,
) -> None:
    payload = _xlsx(_valid_rows())
    monkeypatch.setattr(core, "fetch_finra", lambda: payload)
    monkeypatch.setattr(core, "fetch_spx", lambda: {"2000-01": 1400.0})
    good = cache.refresh()
    assert good["stale"] is False and good["last_error"] is None
    assert good["as_of"] == _months(core.MIN_ROWS)[-1]

    def fail() -> bytes:
        raise RuntimeError("finra down")

    monkeypatch.setattr(core, "fetch_finra", fail)
    with caplog.at_level(logging.WARNING, logger="modules.margin_debt.cache"):
        bad = cache.refresh()
    assert bad["stale"] is True
    assert "finra down" in str(bad["last_error"])
    assert bad["rows"] == good["rows"]
    assert "finra down" in caplog.text


def test_refresh_409_when_busy(make_app: Callable[..., FastAPI]) -> None:
    c = TestClient(make_app())
    cache._refresh_lock.acquire()
    try:
        assert c.post("/margin-debt/api/refresh").status_code == 409
    finally:
        cache._refresh_lock.release()


def test_dashboard_and_api_data(
    make_app: Callable[..., FastAPI],
    monkeypatch: pytest.MonkeyPatch,
    restore_state: None,
) -> None:
    c = TestClient(make_app())
    monkeypatch.setattr(config, "HOT_YOY", 0.5)
    empty = c.get("/margin-debt/")
    assert empty.status_code == 200 and "No data yet. Click Refresh." in empty.text
    assert "const HOT = 50.0;" in empty.text

    payload = _xlsx(_valid_rows())
    monkeypatch.setattr(core, "fetch_finra", lambda: payload)
    monkeypatch.setattr(core, "fetch_spx", lambda: {"2000-01": 1400.0})
    r = c.post("/margin-debt/api/refresh")
    assert r.status_code == 200

    page = c.get("/margin-debt/")
    assert page.status_code == 200 and _months(core.MIN_ROWS)[-1] in page.text

    api = c.get("/margin-debt/api/data")
    assert api.status_code == 200
    body = json.loads(api.text, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    assert len(body["rows"]) == core.MIN_ROWS and body["as_of"] == _months(core.MIN_ROWS)[-1]
