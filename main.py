#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to pass 100,000 visits
within the 30 days after a snapshot.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) and writes
{"ranked": [game ids]} with at most 10 ids, all under 25,000 total visits,
likeliest breakout first.

Input/output: the grader mounts one case at <input dir>/<id>.in and reads the
answer from <output dir>/<id>.out, passing the dirs via MAKEFUN_INPUT_DIR
and MAKEFUN_OUTPUT_DIR (on the docker driver these are /input and /output).
This program also accepts input/output paths as arguments (for local
testing) and falls back to stdin/stdout.

Method (fitted on the 12 public practice snapshots, whose outcomes are
known; the model is deliberately small so it transfers to fresh draws):

- Each game's post-release daily history is scored on its own: a robust
  recent level (median of the last 3 days, one-day spikes dropped), a
  log-linear growth rate over the last 14 days, and a spike check (a lone
  huge day that decays afterwards is a burst, not growth).
- The 30-day future is projected by compounding that growth rate (capped),
  adjusted by the week's platform drift, measured as the median growth rate
  of the snapshot's established games (age > 60 days): in a viral week the
  whole platform drifts up and growers grow faster; in a down week growth
  is suppressed.
- Staying power multiplies the projection: games whose visits became
  favorites and whose sessions run long keep growing; low-favorite,
  short-session growers fade. The factor is exponential in favorites share
  and session length, so a near-zero favorite share is a real penalty.
- A launch's first days run hot, so a game with 3 or fewer days of history
  is credited with at most 1,500 visits/day of level.
- A game is picked when its projected 30-day total clears 100,000 visits
  (log margin > 0.15), ranked by that margin, at most 10 picks.
- A week where nothing breaks out must answer empty: when the week's drift
  is clearly negative and even the best game's margin is weak, output [].

Pure standard library, deterministic (ties break by game id), no network,
no randomness; runs in milliseconds on a 340-game snapshot.
"""

import json
import math
import os
import statistics
import sys

# --- fitted constants (see module docstring) ---
WINDOW = 14          # days of history the growth rate is fitted on
GROWTH_SHRINK = 0.85  # shrink on the fitted daily log-growth rate
GROWTH_CAP = 0.20     # fastest daily log-growth credited
GROWTH_FLOOR = -0.02  # slowest daily log-growth credited
DRIFT_COEF = 1.0      # weight of the week's platform drift on growth
SPIKE_CUT = 4.0       # max/median ratio that marks a one-day spike
FAV_W = 4.0           # weight of favorites share in the staying-power factor
SESS_W = 0.5          # weight of session length in the staying-power factor
YOUNG_DAYS = 3        # history at or below which the level cap applies
YOUNG_LEVEL_CAP = 1500.0
PICK_MARGIN = 0.15    # log projected-total/100k above which a game is picked
THR_DRIFT = 16.0      # threshold falls in up weeks, rises in down weeks
EMPTY_BEST_MARGIN = 0.5   # best margin below which a down week answers []
EMPTY_DRIFT = -0.012      # platform drift below which a week counts as down
MAX_PICKS = 10
ELIGIBLE_VISITS = 25000
TARGET_VISITS = 100000


def ols_slope(xs, ys):
    """Least-squares slope of ys on xs (0.0 when fewer than two points)."""
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def clean_level(hist):
    """Median of the last 3 days, dropping days that look like one-day spikes."""
    if len(hist) <= 3:
        return float(statistics.median(hist))
    last = hist[-3:]
    base = statistics.median(hist[:-3])
    kept = [v for v in last if v <= 3.0 * max(1.0, base)]
    return float(statistics.median(kept if kept else last))


def raw_slope(game):
    """Unadjusted log-linear growth over the full post-release history.

    Used only for the week's platform drift, so that a spike in one
    established game cannot drag the whole week's drift down.
    """
    daily = game.get("daily_visits") or []
    hist = list(daily)
    while hist and hist[0] == 0:
        hist = hist[1:]
    if len(hist) < 2:
        return 0.0
    return ols_slope(list(range(len(hist))),
                     [math.log(v + 1) for v in hist])


def analyse(game):
    """Per-game features from the raw record. Only post-release days count."""
    daily = game.get("daily_visits") or []
    hist = list(daily)
    while hist and hist[0] == 0:
        hist = hist[1:]
    if not hist:
        hist = [0]
    visits = int(game.get("visits") or 0)
    fav = float(game.get("favorites") or 0) / max(1, visits)
    sess = float(game.get("avg_session_min") or 0.0)
    n = len(hist)

    level = clean_level(hist)

    # Log-linear growth over the last WINDOW days; short histories are shrunk.
    w = min(WINDOW, n)
    window = hist[-w:]
    rate = ols_slope(list(range(w)), [math.log(v + 1) for v in window])
    if n < WINDOW:
        rate *= n / WINDOW

    # One-day spike: a day far above the rest, with the days after it falling.
    top = max(hist)
    rest = list(hist)
    rest.remove(top)
    med_rest = statistics.median(rest) if rest else 1.0
    spike = top / max(1.0, med_rest)
    imax = hist.index(top)
    after = hist[imax + 1:]
    decay_after = (sum(after) / len(after) / top) if after else 1.0
    if spike > SPIKE_CUT and decay_after < 0.8:
        level *= 0.5
        rate = min(rate, 0.0)

    # A launch's first days run hot; credit a young game with at most the cap.
    if n <= YOUNG_DAYS and level > YOUNG_LEVEL_CAP:
        level = YOUNG_LEVEL_CAP

    return {
        "id": str(game.get("id")),
        "visits": visits,
        "fav": fav,
        "sess": sess,
        "level": level,
        "rate": rate,
        "n": n,
    }


def project30(level, rate):
    """Projected visits over the next 30 days at a constant daily log-rate."""
    if level <= 0:
        return 0.0
    if abs(rate) < 1e-9:
        return level * 30.0
    return level * (math.exp(30.0 * rate) - 1.0) / (math.exp(rate) - 1.0)


def rank(snapshot):
    games = snapshot.get("games") or []

    # Week drift: median growth rate of the established games (age > 60 days).
    established = []
    for g in games:
        try:
            age = int(g.get("days_since_release") or 0)
        except (TypeError, ValueError):
            age = 0
        if age > 60:
            established.append(raw_slope(g))
    drift = statistics.median(established) if established else 0.0

    scored = []
    for g in games:
        try:
            visits = int(g.get("visits") or 0)
        except (TypeError, ValueError):
            continue
        if visits >= ELIGIBLE_VISITS:
            continue
        f = analyse(g)
        rate = max(GROWTH_FLOOR,
                   min(GROWTH_CAP, GROWTH_SHRINK * f["rate"] + DRIFT_COEF * drift))
        total = f["visits"] + project30(f["level"], rate)
        quality = math.exp(FAV_W * (f["fav"] - 0.05)
                           + SESS_W * (f["sess"] - 14.0) / 20.0)
        total *= quality
        margin = math.log(max(1.0, total) / TARGET_VISITS)
        scored.append((margin, f["id"]))

    scored.sort(key=lambda t: (-t[0], t[1]))
    if scored and scored[0][0] < EMPTY_BEST_MARGIN and drift < EMPTY_DRIFT:
        return []
    threshold = PICK_MARGIN - THR_DRIFT * drift
    return [gid for margin, gid in scored if margin > threshold][:MAX_PICKS]


def read_input(argv):
    """Return (snapshot, out_path). argv paths win; then env/mount dirs; then stdin."""
    if len(argv) >= 2:
        with open(argv[1], "r", encoding="utf-8-sig") as fh:
            snap = json.load(fh)
        return snap, (argv[2] if len(argv) >= 3 else None)
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR")
    if not in_dir and os.path.isdir("/input"):
        in_dir = "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    if in_dir and os.path.isdir(in_dir):
        names = sorted(fn for fn in os.listdir(in_dir) if fn.endswith(".in"))
        if names:
            case = names[0][:-3]
            with open(os.path.join(in_dir, names[0]), "r",
                      encoding="utf-8-sig") as fh:
                snap = json.load(fh)
            return snap, os.path.join(out_dir, case + ".out")
    snap = json.load(sys.stdin)
    return snap, None


def main(argv):
    try:
        snapshot, out_path = read_input(argv)
    except Exception:
        # A snapshot we cannot read still needs a valid answer file.
        snapshot, out_path = {"games": []}, None
        if len(argv) >= 3:
            out_path = argv[2]
    try:
        picks = rank(snapshot)
    except Exception:
        picks = []
    text = json.dumps({"ranked": picks}, separators=(",", ":"))
    if out_path:
        parent = os.path.dirname(out_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        sys.stdout.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
