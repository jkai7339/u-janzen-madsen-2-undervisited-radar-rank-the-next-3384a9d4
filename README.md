# Undervisited Radar

[![make.fun · u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/jkai7339/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/jkai7339/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4?utm_source=github&utm_medium=readme&utm_campaign=u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

A forecaster for make.fun's **Undervisited Radar: Rank the Next Roblox Breakout** bounty. It reads one snapshot of Roblox game records and writes a ranked shortlist (at most 10) of the games under 25,000 total visits most likely to pass 100,000 visits within the following 30 days — the likeliest first, and an empty list when the week looks like nothing will break out.

## Run it

The grader mounts one case at `/input/<id>.in` and reads the answer from `/output/<id>.out`:

```sh
python3 main.py
```

For local testing, pass the input and output paths:

```sh
python3 main.py snapshot.json answer.json
# or: cat snapshot.json | python3 main.py
```

Python 3.13, standard library only, no network, deterministic, ~0.05 s on a 340-game snapshot.

## How it ranks

Fitted on the 12 public practice snapshots (whose outcomes are known) and checked against them: **10.13 / 13 total score, all 13 cases pass the 0.4 bar, 12 pass 0.6**; the three no-breakout weeks all answer empty (score 1.0) and the worked example answers exactly `["g114"]`.

- **Per-game trend, not level alone.** Each game's post-release daily history gets a robust recent level (median of the last 3 days, one-day spikes dropped) and a log-linear growth rate over the last 14 days. A lone huge day that decays afterwards is treated as a burst, not growth; a launch's first days run hot, so a game with 3 or fewer days of history is credited with at most 1,500 visits/day.
- **The 30-day future is a projection, not a snapshot.** The growth rate is compounded over 30 days (capped), so a steady grower at 800 visits/day outranks a flat game at 1,500/day — the flat game can only add ~45,000 visits, the grower can clear 100,000.
- **Week drift.** The median growth rate of the snapshot's established games (age > 60 days) measures the week's platform drift and shifts every game's growth rate and the pick threshold: viral weeks lift all growers and loosen the bar (up to 10 picks), down weeks suppress growth and tighten it.
- **Staying power.** Favorites share and session length multiply the projection exponentially, so a near-zero favorite share is a real penalty: growers nobody favorites fade.
- **Knowing when to say nothing.** When the week's drift is clearly negative and even the best game projects weakly, the answer is an empty list — in a week where nothing breaks out, any pick scores 0.

## Files

- `main.py` — the whole program (entrypoint).
- `README.md` — this file.
- `LICENSE` — MIT.
