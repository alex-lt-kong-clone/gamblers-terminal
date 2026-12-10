import json
import logging
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.cot import cache, config, core


def _weeks(n: int, start: date = date(2015, 1, 6)) -> list[str]:
    return [(start + timedelta(weeks=i)).isoformat() for i in range(n)]


def _raw_row(
    code: str,
    dt: str,
    oi: object = "100000",
    lev_l: object = "20000",
    lev_s: object = "30000",
    am_l: object = "50000",
    am_s: object = "10000",
) -> dict[str, object]:
    return {
        "cftc_contract_market_code": code,
        "report_date_as_yyyy_mm_dd": f"{dt}T00:00:00.000",
        "open_interest_all": oi,
        "lev_money_positions_long": lev_l,
        "lev_money_positions_short": lev_s,
        "asset_mgr_positions_long": am_l,
        "asset_mgr_positions_short": am_s,
    }


def _valid_payload(n: int = core.MIN_ROWS) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for i, dt in enumerate(_weeks(n)):
        out.append(_raw_row("13874A", dt, oi=str(100000 + i * 10), lev_l=str(20000 + i), lev_s="30000", am_l=str(50000 + i), am_s="10000"))
        out.append(_raw_row("209742", dt, oi=str(50000 + i * 5), lev_l="15000", lev_s=str(10000 + i), am_l="25000", am_s="5000"))
    return out


def test_parse_cftc_sorts_filters_unknown_and_computes_nets() -> None:
    payload = list(reversed(_valid_payload())) + [_raw_row("999999", "2024-01-02")]
    parsed = core.parse_cftc(payload)
    assert set(parsed) == {"es", "nq"}
    assert len(parsed["es"]) == core.MIN_ROWS and len(parsed["nq"]) == core.MIN_ROWS
    assert parsed["es"][0] == ("2015-01-06", 100000, -10000, 40000)
    assert parsed["nq"][0] == ("2015-01-06", 50000, 5000, 20000)


@pytest.mark.parametrize(
    "mutator, error",
    [
        pytest.param(lambda p: p[:20], "at least", id="too-few-rows"),
        pytest.param(lambda p: [r for r in p if r["cftc_contract_market_code"] == "13874A"], "at least", id="missing-contract"),
        pytest.param(lambda p: [{**p[0], "report_date_as_yyyy_mm_dd": "2024-02-30"}, *p[1:]], "day is out of range", id="invalid-calendar-date"),
        pytest.param(lambda p: [{**p[0], "report_date_as_yyyy_mm_dd": "２０２４-01-02"}, *p[1:]], "bad CFTC date", id="non-ascii-date"),
        pytest.param(lambda p: [{**p[0], "open_interest_all": "0"}, *p[1:]], "non-positive", id="zero-oi"),
        pytest.param(lambda p: [{**p[0], "open_interest_all": "nan"}, *p[1:]], "non-finite", id="nan-oi"),
        pytest.param(lambda p: [{**p[0], "lev_money_positions_long": True}, *p[1:]], "bad number", id="bool-val"),
        pytest.param(lambda p: [{**p[0], "asset_mgr_positions_short": None}, *p[1:]], "bad number", id="none-val"),
        pytest.param(lambda p: [p[0], *p], "duplicate", id="duplicate-date"),
    ],
)
def test_parse_cftc_rejects_invalid_inputs(
    mutator: Callable[[list[dict[str, object]]], list[dict[str, object]]],
    error: str,
) -> None:
    with pytest.raises(ValueError, match=error):
        core.parse_cftc(mutator(_valid_payload()))


@pytest.mark.parametrize("payload", [{"error": "bad"}, [{}] * core._LIMIT], ids=["non-list", "truncated"])
def test_fetch_cftc_rejects_bad_or_truncated_payload(monkeypatch: pytest.MonkeyPatch, payload: object) -> None:
    monkeypatch.setattr(
        "modules.cot.core.requests.get",
        lambda *_a, **_kw: SimpleNamespace(json=lambda: payload, raise_for_status=lambda: None),
    )
    with pytest.raises(ValueError, match="CFTC JSON"):
        core.fetch_cftc()


def test_compute_as_of_uses_earliest_market_date(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _valid_payload(core.MIN_ROWS + 1)[:-1]  # nq lags es by 1 week
    monkeypatch.setattr(core, "fetch_cftc", lambda: payload)
    monkeypatch.setattr(core, "fetch_closes", lambda _t: {"2015-01-06": 2000.0})
    assert core.compute()["as_of"] == _weeks(core.MIN_ROWS)[-1]


def test_fetch_closes_drops_nan_inf_and_nonpositive(monkeypatch: pytest.MonkeyPatch) -> None:
    idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"])
    df = pd.DataFrame({"Close": [4742.8, float("nan"), float("inf"), 0.0, -5.0]}, index=idx)
    monkeypatch.setattr("modules.cot.core.yf.Ticker", lambda _t: SimpleNamespace(history=lambda **_kw: df))
    assert core.fetch_closes("^GSPC") == {"2024-01-02": 4742.8}


def test_derive_metrics_holiday_fallback_and_zscore(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "Z_WINDOW", 4)
    rows = [
        ("2024-07-02", 1000, 100, 200),
        ("2024-07-09", 1000, 200, 200),
        ("2024-07-16", 1000, 300, 200),
        ("2024-07-23", 1000, 400, 200),
    ]
    # 2024-07-02 falls back to prior trading day 2024-07-01; 2024-07-16 has no close within 5 days
    closes = {"2024-07-01": 5475.0, "2024-07-09": 5576.0, "2024-07-23": 5555.0}
    out = core.derive(rows, closes)
    assert out[0]["price"] == pytest.approx(5475.0)
    assert out[0]["lev_chg"] is None and out[0]["am_chg"] is None
    assert out[0]["lev_z"] is None and out[2]["lev_z"] is None
    assert out[1]["lev_chg"] == 100 and out[1]["am_chg"] == 0
    assert out[2]["price"] is None
    # lev_pcts = [0.1, 0.2, 0.3, 0.4] -> mean 0.25, pop std sqrt(0.0125), z of 0.4 = 0.15 / sqrt(0.0125)
    assert out[3]["lev_pct"] == pytest.approx(0.4)
    assert out[3]["lev_z"] == round(0.15 / (0.0125 ** 0.5), 3)
    # constant am_pct = 0.2 -> variance 0 -> z is None (no ZeroDivisionError / NaN)
    assert out[3]["am_z"] is None
    # Regression: float residue gives var > 0 for some constants (e.g. -0.0546); must be None, not ±1.0
    assert core._zscore([-0.0546] * 156, 155, 156) is None


@pytest.fixture
def restore_state() -> Iterator[None]:
    snap = dict(cache._cache._state)
    yield
    cache._cache._state.clear()
    cache._cache._state.update(snap)


def _stub_fetches(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _valid_payload()
    monkeypatch.setattr(core, "fetch_cftc", lambda: payload)
    monkeypatch.setattr(core, "fetch_closes", lambda t: {"2015-01-06": 2002.6 if t == "^GSPC" else 4110.8})


def test_cache_refresh_keeps_last_good_on_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    restore_state: None,
) -> None:
    _stub_fetches(monkeypatch)
    good = cache.refresh()
    assert good["stale"] is False and good["last_error"] is None
    assert good["as_of"] == _weeks(core.MIN_ROWS)[-1]

    def fail() -> list[dict[str, object]]:
        raise RuntimeError("cftc down")

    monkeypatch.setattr(core, "fetch_cftc", fail)
    with caplog.at_level(logging.WARNING, logger="modules.cot.cache"):
        bad = cache.refresh()
    assert bad["stale"] is True
    assert "cftc down" in str(bad["last_error"])
    assert bad["markets"] == good["markets"]
    assert "cftc down" in caplog.text


def test_refresh_409_when_busy(make_app: Callable[..., FastAPI]) -> None:
    c = TestClient(make_app())
    cache._cache._refresh_lock.acquire()
    try:
        assert c.post("/cot/api/refresh").status_code == 409
    finally:
        cache._cache._refresh_lock.release()


def test_dashboard_and_api_data(
    make_app: Callable[..., FastAPI],
    monkeypatch: pytest.MonkeyPatch,
    restore_state: None,
) -> None:
    c = TestClient(make_app())
    empty = c.get("/cot/")
    assert empty.status_code == 200 and "No data yet. Click Refresh." in empty.text
    assert 'id="range-start"' not in empty.text

    _stub_fetches(monkeypatch)
    assert c.post("/cot/api/refresh").status_code == 200

    page = c.get("/cot/")
    assert page.status_code == 200 and _weeks(core.MIN_ROWS)[-1] in page.text
    assert 'id="price-chart"' in page.text and 'id="pct-chart"' in page.text and 'id="z-chart"' in page.text
    assert 'data-market="es"' in page.text and 'data-market="nq"' in page.text

    api = c.get("/cot/api/data")
    assert api.status_code == 200
    body = json.loads(api.text, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
    assert set(body["markets"]) == {"es", "nq"}
    assert len(body["markets"]["es"]) == core.MIN_ROWS
    assert body["markets"]["es"][0]["price"] == pytest.approx(2002.6)
    assert body["markets"]["nq"][0]["price"] == pytest.approx(4110.8)
