# Aurora Predictions Bot

[![make.fun bounty](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/wangfeilong481-prog/aurora-predictions-bot/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/wangfeilong481-prog/aurora-predictions-bot/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01)

Original live paper-trading bot for the make.fun free-entry bounty
[predicted-predictions-week-01](https://make.fun/bounty/predicted-predictions-week-01) on predicted.gg (simulated funds only).

Strategy: high-probability carry on binary prediction contracts. Prices come
from Polymarket's public order book; the bot buys small stakes (~0.7% of
equity, max 4 positions) in near-certain, tight-spread, high-volume contracts
resolving inside the race window, exits near $1 or if the thesis breaks, and
runs a tiny rotation sleeve to meet the minimum-fills gate. The scoring
metric MPPM (gamma=10) penalises volatility and drawdowns, so sizing stays
small and turnover low.

- `main.py` — sandbox entrypoint: verifies and copies `PREDICTED.json` to output.
- `strategy.py` — live bot (runs on the entrant's machine; keys never committed).
- `PREDICTED.json` — signed bind receipt tying this entry to its predicted.gg agent.
- Orders carry `client_order_id` tags `mf1.<commit8>.<n>`.

License: MIT.
