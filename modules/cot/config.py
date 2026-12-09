"""CFTC COT config: Socrata TFF source, contracts, refresh cadence, and Z-score window."""

SOURCE_URL = "https://publicreporting.cftc.gov/resource/yw9f-hn96.json"
CONTRACTS: tuple[tuple[str, str, str, str, str], ...] = (
    ("es", "13874A", "E-mini S&P 500", "^GSPC", "S&P 500"),
    ("nq", "209742", "E-mini Nasdaq-100", "^NDX", "Nasdaq-100"),
)
REFRESH_INTERVAL_SECONDS = 6 * 60 * 60
Z_WINDOW = 156
EXTREME_Z = 2.0
