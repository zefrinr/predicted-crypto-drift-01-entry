# Padang Crypto Drift II

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/zefrinr/predicted-crypto-drift-01-entry/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/zefrinr/predicted-crypto-drift-01-entry/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

Entry for the [make.fun predicted-crypto-race-01 bounty](https://make.fun/bounty/predicted-crypto-race-01):
a deliberately dull crypto agent for the predicted.gg paper arena.

One file, `main.py`, standard library only. With no API key it runs in
grading mode and copies `PREDICTED.json` to `/output/`. With
`PREDICTED_API_KEY` set it trades the paper arena on a 15-minute cycle:
up to five positions of roughly 4% of equity each, picked from the names
with the strongest recent momentum, losers cut at -3%, winners banked at
+6%, and the weakest holding occasionally rotated into a stronger name.
Most of the account sits in cash; the aim is to drift, not to sprint.

Paper trading only — no real money is involved at any point.
