# Gambler's Terminal

One FastAPI app: a landing page mounting each tool as a self-contained **module**
(`modules/<slug>/` exposing `MODULE`) — one port, shared auth, Swagger at `/docs`.

| Module | URL | What |
|---|---|---|
| P/E Monitor | `/pe-monitor` | Forward & TTM P/E watchlist. |
| Pyramiding Calculator | `/averaging-calc` | Shares to add to move a position's P/L% to a target. |
| AI Ratios | `/ai-ratios` | S&P 500 AI-exposure share. |
| Margin Debt | `/margin-debt` | FINRA monthly margin debt and leverage regimes vs. S&P 500, Nasdaq-100, and Baa–10Y spreads. |
| Crypto Tracker | `/crypto-tracker` | Multi-asset crypto portfolio TWR / MWR / CAGR from on-chain flows. |

## Run

```bash
uv sync --locked --no-dev
cp config.sample.toml config.toml
cp modules/pe_monitor/config.sample.toml modules/pe_monitor/config.toml
cp modules/crypto_tracker/portfolio.sample.csv modules/crypto_tracker/portfolio.csv
uv run --no-sync python -m core --config config.toml
```

`--config` is mandatory (or `GAMBLERS_TOOLBOX_CONFIG`). It holds only shared concerns
(`host`, `port`, `secret_key`, `auth_tokens`, `enable_schedulers`); modules keep their
own. Schedulers run in-process — run one worker (or `enable_schedulers = false` on
extra replicas).

**Auth** is off until `auth_tokens` is set (then a strong `secret_key` is required);
open `?token=<uuid>` once for a cookie. **Add a module**: drop a package under
`modules/` exposing `MODULE`.

## Tests

```bash
uv sync --locked && uv run --no-sync pytest
```

## Dependencies

Regenerate `uv.lock` after editing `pyproject.toml`:

```bash
uv lock
```

`pyproject.toml` sets `exclude-newer = "14 days"` as a supply-chain cooldown.
To exempt an urgent security fix for a single package:

```bash
uv lock --upgrade-package <pkg> --exclude-newer-package <pkg>=false
```

## Update

```bash
git pull
uv sync --locked --no-dev
```
