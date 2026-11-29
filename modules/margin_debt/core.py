"""Fetch, parse, and derive FINRA margin debt and S&P 500 leverage metrics."""

import io
import math
import re
from typing import TypedDict

import openpyxl
import requests
import yfinance as yf

from . import config

_HTTP_TIMEOUT = 15
_MONTH_RE = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
MIN_ROWS = 300
HEADER = (
    "Year-Month",
    "Debit Balances in Customers' Securities Margin Accounts",
    "Free Credit Balances in Customers' Cash Accounts",
    "Free Credit Balances in Customers' Securities Margin Accounts",
)

Month = TypedDict(
    "Month",
    {
        "month": str,
        "debit": float,
        "credit": float,
        "net_credit": float,
        "debit_yoy": float | None,
        "spx": float | None,
        "spx_yoy": float | None,
        "debit_per_spx": float | None,
        "hot": bool,
        "rollover": bool,
        "regime": str | None,
    },
)


def _month_num(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:])


def fetch_finra() -> bytes:
    resp = requests.get(
        config.SOURCE_URL,
        headers={"User-Agent": "Mozilla/5.0"},
        timeout=_HTTP_TIMEOUT,
    )
    resp.raise_for_status()
    return bytes(resp.content)


def parse_finra(data: bytes) -> list[tuple[str, float, float]]:
    ws = openpyxl.load_workbook(io.BytesIO(data), data_only=True).worksheets[0]
    rows = ws.iter_rows(max_col=4, values_only=True)
    if next(rows, None) != HEADER:
        raise ValueError("unexpected FINRA header")
    parsed: list[tuple[str, float, float]] = []
    for a, b, c, d in rows:
        if not (isinstance(a, str) and _MONTH_RE.fullmatch(a)) or not all(
            type(v) in (int, float) and math.isfinite(v) for v in (b, c, d or 0)
        ):
            raise ValueError(f"bad FINRA row: {a!r}")
        parsed.append((a, float(b), float(c) + float(d or 0)))
    parsed.sort(key=lambda r: r[0])
    if len(parsed) < MIN_ROWS:
        raise ValueError(f"expected at least {MIN_ROWS} rows, got {len(parsed)}")
    nums = [_month_num(m) for m, _, _ in parsed]
    if nums != list(range(nums[0], nums[0] + len(nums))):
        raise ValueError("FINRA months must be unique and contiguous")
    return parsed


def fetch_spx() -> dict[str, float]:
    hist = yf.Ticker(config.SPX_TICKER).history(period="max", interval="1mo")
    out = {
        ts.strftime("%Y-%m"): float(c)
        for ts, c in hist["Close"].items()
        if 0 < c < float("inf")
    }
    if not out:
        raise ValueError("no valid S&P 500 closes returned")
    return out


def derive(
    finra: list[tuple[str, float, float]], spx: dict[str, float]
) -> list[Month]:
    out: list[Month] = []
    record = 0.0
    base: float | None = None
    for month, debit, credit in finra:
        record = max(record, debit)
        spx_val = spx.get(month)
        if len(out) >= 12:
            prev = out[-12]
            debit_yoy: float | None = debit / prev["debit"] - 1.0
            prev_spx = spx.get(prev["month"])
            spx_yoy: float | None = (
                spx_val / prev_spx - 1.0
                if spx_val is not None and prev_spx is not None
                else None
            )
        else:
            debit_yoy = None
            spx_yoy = None
        if spx_val is not None:
            ratio = debit / spx_val
            if base is None:
                base = ratio
            debit_per_spx: float | None = 100.0 * ratio / base
        else:
            debit_per_spx = None
        high_12m = max([r["debit"] for r in out[-11:]] + [debit])
        hot = (
            debit_yoy is not None
            and debit_yoy >= config.HOT_YOY
            and debit >= config.HOT_NEAR_RECORD * record
        )
        rollover = debit <= (1.0 - config.ROLLOVER_DROP) * high_12m and any(
            r["hot"] for r in out[-12:]
        )
        if rollover:
            regime: str | None = "Rollover"
        elif hot:
            regime = "Hot"
        elif debit_yoy is None:
            regime = None
        elif debit_yoy >= 0.0:
            regime = "Expanding"
        else:
            regime = "Contracting"
        out.append(
            {
                "month": month,
                "debit": debit,
                "credit": credit,
                "net_credit": credit - debit,
                "debit_yoy": debit_yoy,
                "spx": spx_val,
                "spx_yoy": spx_yoy,
                "debit_per_spx": debit_per_spx,
                "hot": hot,
                "rollover": rollover,
                "regime": regime,
            }
        )
    return out


def summary(rows: list[Month]) -> dict[str, object]:
    latest = rows[-1]
    record_max = max(r["debit"] for r in rows)
    armed = any(r["hot"] for r in rows[-12:])
    rollover_at = (
        (1.0 - config.ROLLOVER_DROP) * max(r["debit"] for r in rows[-11:])
        if armed
        else None
    )
    return {
        "as_of": latest["month"],
        "latest": latest,
        "record": latest["debit"] == record_max,
        "rollover_at": rollover_at,
    }


def compute() -> dict[str, object]:
    rows = derive(parse_finra(fetch_finra()), fetch_spx())
    return {"rows": rows, **summary(rows)}
