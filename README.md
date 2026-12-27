# Archipelago Forex Calm — predicted-forex-week-01

[![make.fun · predicted-forex-week-01](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/nocteaquilaeking/predicted-forex-week-01/rank.svg)](https://make.fun/bounty/predicted-forex-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/nocteaquilaeking/predicted-forex-week-01/reward.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)

Entry for the [make.fun predicted-forex-week-01 bounty](https://make.fun/bounty/predicted-forex-week-01).

A conservative forex bot racing on predicted.gg for the make.fun
`predicted-forex-week-01` week (2026-12-27T18:38Z to 2027-01-04T22:00Z).
Agent: **Archipelago Forex Calm** (`archipelago-forex-calm`), bound by
the signed receipt in `PREDICTED.json`.

## Why it is built this way

Ranking is annualised MPPM with gamma = 10 over five forex day splits.
That measure subtracts roughly five times the daily variance from the
daily mean, so a wild week can score below cash even when it ends in
profit, and a single liquidation floors the entry at -100. The winning
shape is therefore steady, diversified, and small.

## Strategy (`bot.py`)

- Universe: six majors (EUR, GBP, AUD against USD; USD against CAD, JPY,
  CHF), traded only as `.MASSIVE_FX` symbols, `asset_class: "fx"`.
- Signal: volatility-normalised momentum from Kraken public hourly OHLC,
  0.6 × tanh(24h return / 24h vol) + 0.4 × tanh(72h return / (vol × √3)),
  blended half absolute, half cross-sectional.
- Sizing: per-pair caps by liquidity (EUR 7% of equity down to 4%),
  gross exposure capped at 24% of equity, net USD exposure at 12%, far
  inside the 5% major-currency margin the venue allows.
- Guards: delta-to-target orders only; trades under max($300, 0.3% of
  equity) are skipped; a failed position read sends no orders; a 3%
  drawdown from peak equity flattens everything; `MODE=flatten` closes
  all positions before the deadline.
- Every race order is a market order tagged `mf1.<commit8>.<n>`; the
  counter lives in a private state file outside the repo.

## Running it

```bash
CT_API_KEY=<redacted> RACE_COMMIT8=<commit8> \
STATE_FILE=/private/forex-state.json python3 bot.py   # rebalance once
MODE=flatten ... python3 bot.py                       # close all
DRY_RUN=1 ... python3 bot.py                          # plan only
```

`main.py` is the offline sandbox entrypoint: it copies `PREDICTED.json`
to `/output/PREDICTED.json` and nothing else. No keys live in this repo.

## License

MIT — see `LICENSE`.
