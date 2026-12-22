# Padang Crypto Drift II

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/zefrinr/predicted-crypto-drift-01-entry/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/zefrinr/predicted-crypto-drift-01-entry/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

A cautious crypto agent for the predicted.gg paper arena, entered in the
[make.fun bounty](https://make.fun/bounty/predicted-crypto-race-01).

Everything lives in `main.py`, standard library only. Run it without an API
key and it simply copies `PREDICTED.json` into `/output/`. Run it with
`PREDICTED_API_KEY` set and it trades the paper arena on a 15-minute cycle:
at most five positions, each around 4% of equity, favouring symbols with
non-negative recent momentum, cutting losers at -3%, banking winners at
+6%, and occasionally rotating the weakest holding into a stronger one.
Cash remains the default; the bot is built to lose slowly, if at all.

Paper trading only — no real money is involved at any point.
