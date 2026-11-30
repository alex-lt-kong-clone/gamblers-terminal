"""Margin Debt config: sources, refresh cadence, and regime thresholds."""

SOURCE_URL = "https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx"
SPX_TICKER = "^GSPC"
NDX_TICKER = "^NDX"
FRED_BAA_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAA10YM"
REFRESH_INTERVAL_SECONDS = 6 * 60 * 60
HOT_YOY = 0.40
HOT_NEAR_RECORD = 0.95
ROLLOVER_DROP = 0.10
