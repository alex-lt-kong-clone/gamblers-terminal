"""Fetch, parse, and derive CFTC TFF positioning for E-mini S&P 500 and Nasdaq-100."""

import math
import re
from datetime import date, timedelta
from typing import TypedDict

import requests
import yfinance as yf

from . import config

_HTTP_TIMEOUT = 20
_LIMIT = 50000
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_SELECT = ",".join((
    "report_date_as_yyyy_mm_dd",
    "cftc_contract_market_code",
    "open_interest_all",
    "lev_money_positions_long",
    "lev_money_positions_short",
    "asset_mgr_positions_long",
    "asset_mgr_positions_short",
))
MIN_ROWS = 500

Week = TypedDict("Week", {
    "date": str, "price": float | None, "oi": int,
    "lev_net": int, "lev_chg": int | None, "lev_pct": float, "lev_z": float | None,
    "am_net": int, "am_chg": int | None, "am_pct": float, "am_z": float | None,
})


def _num(raw: object) -> float:
    if isinstance(raw, bool) or raw is None:
        raise ValueError(f"bad number: {raw!r}")
    val = float(str(raw))
    if not math.isfinite(val):
        raise ValueError(f"non-finite number: {raw!r}")
    return val


def fetch_cftc() -> list[dict[str, object]]:
    codes = ",".join(f"'{c.code}'" for c in config.CONTRACTS)
    resp = requests.get(
        config.SOURCE_URL,
        params={
            "$select": _SELECT,
            "$where": f"cftc_contract_market_code in ({codes})",
            "$order": "report_date_as_yyyy_mm_dd ASC, cftc_contract_market_code ASC",
            "$limit": str(_LIMIT),
        },
        timeout=_HTTP_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, list) or len(data) >= _LIMIT:
        raise ValueError("unexpected or truncated CFTC JSON payload")
    return data


def parse_cftc(raw: list[dict[str, object]]) -> dict[str, list[tuple[str, int, int, int]]]:
    code_to_key = {c.code: c.key for c in config.CONTRACTS}
    grouped: dict[str, dict[str, tuple[int, int, int]]] = {c.key: {} for c in config.CONTRACTS}
    for row in raw:
        key = code_to_key.get(str(row.get("cftc_contract_market_code", "")))
        if key is None:
            continue
        dt_raw = str(row.get("report_date_as_yyyy_mm_dd", ""))[:10]
        if not _DATE_RE.fullmatch(dt_raw):
            raise ValueError(f"bad CFTC date: {dt_raw!r}")
        date.fromisoformat(dt_raw)
        oi = round(_num(row.get("open_interest_all")))
        if oi <= 0:
            raise ValueError(f"non-positive open interest on {dt_raw}")
        lev_net = round(_num(row.get("lev_money_positions_long")) - _num(row.get("lev_money_positions_short")))
        am_net = round(_num(row.get("asset_mgr_positions_long")) - _num(row.get("asset_mgr_positions_short")))
        if dt_raw in grouped[key]:
            raise ValueError(f"duplicate CFTC date {dt_raw} for {key}")
        grouped[key][dt_raw] = (oi, lev_net, am_net)

    out: dict[str, list[tuple[str, int, int, int]]] = {}
    for key, entries in grouped.items():
        if len(entries) < MIN_ROWS:
            raise ValueError(f"expected at least {MIN_ROWS} rows for {key}, got {len(entries)}")
        out[key] = [(dt, *entries[dt]) for dt in sorted(entries)]
    return out


def fetch_closes(ticker: str, start: str = "2006-06-01") -> dict[str, float]:
    closes = yf.Ticker(ticker).history(start=start, interval="1d")["Close"]
    out = {ts.strftime("%Y-%m-%d"): float(c) for ts, c in closes.items() if 0 < c < float("inf")}
    if not out:
        raise ValueError(f"no valid {ticker} closes returned")
    return out


def _nearest_close(closes: dict[str, float], iso_date: str) -> float | None:
    d = date.fromisoformat(iso_date)
    for lag in range(6):
        val = closes.get((d - timedelta(days=lag)).isoformat())
        if val is not None:
            return round(val, 2)
    return None


def _zscore(vals: list[float], idx: int, window: int) -> float | None:
    if idx + 1 < window:
        return None
    chunk = vals[idx - window + 1 : idx + 1]
    mean = sum(chunk) / window
    var = sum((x - mean) ** 2 for x in chunk) / window
    return round((vals[idx] - mean) / math.sqrt(var), 3) if min(chunk) < max(chunk) and var > 0 else None


def derive(rows: list[tuple[str, int, int, int]], closes: dict[str, float]) -> list[Week]:
    lev_pcts = [lev / oi for _, oi, lev, _ in rows]
    am_pcts = [am / oi for _, oi, _, am in rows]
    out: list[Week] = []
    for i, (dt, oi, lev, am) in enumerate(rows):
        out.append(Week(
            date=dt,
            price=_nearest_close(closes, dt),
            oi=oi,
            lev_net=lev,
            lev_chg=lev - rows[i - 1][2] if i else None,
            lev_pct=round(lev_pcts[i], 4),
            lev_z=_zscore(lev_pcts, i, config.Z_WINDOW),
            am_net=am,
            am_chg=am - rows[i - 1][3] if i else None,
            am_pct=round(am_pcts[i], 4),
            am_z=_zscore(am_pcts, i, config.Z_WINDOW),
        ))
    return out


def compute() -> dict[str, object]:
    parsed = parse_cftc(fetch_cftc())
    markets = {c.key: derive(parsed[c.key], fetch_closes(c.ticker)) for c in config.CONTRACTS}
    latest = {key: rows[-1] for key, rows in markets.items()}
    as_of = min(row["date"] for row in latest.values())
    return {"markets": markets, "latest": latest, "as_of": as_of}
