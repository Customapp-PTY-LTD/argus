"""Index bands rule: fade the first close outside a Bollinger band.

A pure, I/O-free port of the ENTRY rule of an external "Index 15-Minute
Bands" tool (read 2026-11-08). The rule, on 5/10/15m bars: when a bar closes
outside Bollinger(20, 2 sigma) for the first time, and the band is flat, and
the bar starts inside a New York time window, and (level 1 only) the VIX is
calm, take the other side - a close below the lower band is a long, a close
above the upper band is a short. The tool's five "levels" loosen the
flatness test and widen the window; LEVELS below mirrors them.

The tool's own exits (target = middle band, stop = half a band width, so
about 1:1) are NOT what argus trades with - the critic refuses RR < 2 - but
backtest() supports them (exits="tool") so the rule can be measured as the
tool defines it, next to an argus-style variant (exits="argus", target
RR_MIN x the stop). random_baseline() answers the question argus asks of any
rule: what would random entries with the same exits have done?

Two flaws in the tool's own backtest are deliberately NOT copied:
  - it compares band width with the median of the WHOLE sample (look-ahead:
    a bar is judged against widths that had not happened yet). Here the median
    is trailing (the TRAILING_BARS bars before the bar, never the bar itself).
  - it lets trades overlap (it steps two bars after an entry, not to the
    exit). Here there is one trade at a time.

No edge is claimed; these are historical frequencies on whatever bars were
passed in, and score()'s weights are declared, not fitted.

Bars are list[dict] with keys time (timezone-aware UTC datetime of the bar
START), open, high, low, close; oldest first, COMPLETED bars only (the caller
drops the forming bar). Bar size is inferred from the MEDIAN spacing of the
last SPACING_BARS bars, so one session gap at the end cannot distort it.
"""

import math
import random
import statistics
from collections import namedtuple
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .critic import RR_MIN

N = 20                  # Bollinger window, in bars
K = 2.0                 # band half-width, in population standard deviations
TRAILING_BARS = 520     # ~20 sessions of 15m bars for the band-width median
MIN_TRAILING = 60       # fewer prior band widths than this -> never flat
DRIFT_BARS = 10         # the middle band is compared with its value this far back
HOLD_HOURS = 2
SPACING_BARS = 20       # bars whose median spacing gives the bar size

# First bar index with a full window (N - 1), then MIN_TRAILING prior widths.
START = N - 1 + MIN_TRAILING

_NY = ZoneInfo("America/New_York")

Level = namedtuple("Level", "name bw_mult drift_mult window vix_gate extremes")

# window = (first, last) bar-START minutes since midnight New York, inclusive.
LEVELS: dict[int, Level] = {
    1: Level("Conservative", 1.0, 0.25, (600, 945), True, False),
    2: Level("Careful", 1.0, 0.25, (600, 945), False, False),
    3: Level("Moderate", 1.25, 0.35, (600, 945), False, False),
    4: Level("Assertive", 1.5, 0.5, (585, 950), False, True),
    5: Level("Aggressive", math.inf, math.inf, (585, 950), False, True),
}

EXITS = ("tool", "argus")


@dataclass
class Setup:
    """A bar that satisfies the rule. `level` is the LOWEST level (1..5) that
    admits it, ignoring the VIX gate. `extreme` is True when the signal came
    only from the %B 0.1 / 0.9 cross, not from a close outside the band."""
    side: int               # +1 fade long, -1 fade short
    index: int
    time: datetime
    close: float
    mid: float
    up: float
    lo: float
    pct_b: float
    bw: float
    bw_median: float
    level: int
    extreme: bool


# ---------------------------------------------------------------- indicators

def bollinger(closes: list, n: int = N, k: float = K) -> list:
    """Per index (mid, up, lo); None for the first n-1. Population standard
    deviation (divide by n), as the tool does."""
    out: list = [None] * len(closes)
    for i in range(n - 1, len(closes)):
        window = closes[i - n + 1:i + 1]
        mid = sum(window) / n
        sd = math.sqrt(sum((x - mid) ** 2 for x in window) / n)
        out[i] = (mid, mid + k * sd, mid - k * sd)
    return out


def pct_b(close: float, up: float, lo: float) -> float:
    """Where the close sits in the band: 0 at the lower band, 1 at the upper.
    0.5 when the band has no width."""
    if up == lo:
        return 0.5
    return (close - lo) / (up - lo)


def band_width(mid: float, up: float, lo: float) -> float:
    """Band width as a percent of the middle band."""
    if mid == 0:
        return 0.0
    return (up - lo) / mid * 100


def ny_minutes(ts: datetime) -> int:
    """Minutes since midnight in America/New_York (DST aware)."""
    local = ts.astimezone(_NY)
    return local.hour * 60 + local.minute


def ny_date(ts: datetime) -> date:
    """The America/New_York calendar date."""
    return ts.astimezone(_NY).date()


def _prior_widths(bands: list, i: int) -> list:
    """Band widths over the TRAILING_BARS bars BEFORE i (i excluded)."""
    return [band_width(*b) for b in bands[max(0, i - TRAILING_BARS):i]
            if b is not None]


def is_flat(bands: list, i: int, level: Level) -> bool:
    """Is the band at i quiet enough for this level?

    Width at i must be <= level.bw_mult x the median width of the bars before
    i (trailing, i excluded; False when fewer than MIN_TRAILING exist), and
    the middle band must have moved no more than level.drift_mult x the band
    span over the last DRIFT_BARS bars. An infinite multiplier (level 5)
    switches that half of the test off but still needs the history."""
    if i < 0 or i >= len(bands) or bands[i] is None:
        return False
    prior = _prior_widths(bands, i)
    if len(prior) < MIN_TRAILING:
        return False
    mid, up, lo = bands[i]
    if not math.isinf(level.bw_mult):
        if band_width(mid, up, lo) > level.bw_mult * statistics.median(prior):
            return False
    if i < DRIFT_BARS or bands[i - DRIFT_BARS] is None:
        return False
    if not math.isinf(level.drift_mult):
        drift = abs(mid - bands[i - DRIFT_BARS][0])
        if drift > level.drift_mult * (up - lo):
            return False
    return True


def _signal(closes: list, bands: list, i: int, extremes: bool) -> tuple:
    """(side, extreme) for bar i; (0, False) when there is no signal. A close
    outside the band wins over the %B cross, so a bar is counted once."""
    if i < 1 or bands[i] is None or bands[i - 1] is None:
        return 0, False
    _, up, lo = bands[i]
    _, p_up, p_lo = bands[i - 1]
    c, p = closes[i], closes[i - 1]
    if c < lo and p >= p_lo:
        return 1, False
    if c > up and p <= p_up:
        return -1, False
    if extremes:
        now, prev = pct_b(c, up, lo), pct_b(p, p_up, p_lo)
        if now < 0.1 and prev >= 0.1:
            return 1, True
        if now > 0.9 and prev <= 0.9:
            return -1, True
    return 0, False


def breach(closes: list, bands: list, i: int, extremes: bool) -> int:
    """+1 (fade long) on the first close below the lower band, -1 (fade short)
    on the first close above the upper band, else 0. With `extremes`, also
    +1 / -1 when %B first crosses below 0.1 / above 0.9. Needs bands[i] and
    bands[i-1]; returns 0 when either is missing."""
    return _signal(closes, bands, i, extremes)[0]


# ----------------------------------------------------------------- detection

def _admit(bars: list, closes: list, bands: list, i: int, lv: Level):
    """(side, extreme) when bar i is a setup at level lv (VIX not considered),
    else None. The cheap tests run first; the median runs only on a breach."""
    if i < 1 or bands[i] is None or bands[i - 1] is None:
        return None
    first, last = lv.window
    if not first <= ny_minutes(bars[i]["time"]) <= last:
        return None
    side, extreme = _signal(closes, bands, i, lv.extremes)
    if not side or not is_flat(bands, i, lv):
        return None
    return side, extreme


def _check_level(level: int) -> None:
    if level not in LEVELS:
        raise ValueError(f"level must be one of {sorted(LEVELS)}, got {level!r}")


def detect(bars: list, level: int = 1):
    """Evaluate ONLY the last bar. Returns a Setup when it breaches (the %B
    extremes count only if `level` allows them), is flat at that level and
    starts inside the level's window, else None. Setup.level is the lowest
    level 1..5 that admits the bar. VIX is not known here: for a level that
    has vix_gate (LEVELS[1]) the caller applies the VIX test."""
    _check_level(level)
    n = len(bars)
    if n < START + 1:
        return None
    closes = [b["close"] for b in bars]
    bands = bollinger(closes)
    i = n - 1
    if _admit(bars, closes, bands, i, LEVELS[level]) is None:
        return None
    for lowest in sorted(LEVELS):
        hit = _admit(bars, closes, bands, i, LEVELS[lowest])
        if hit is not None:
            side, extreme = hit
            mid, up, lo = bands[i]
            return Setup(
                side=side, index=i, time=bars[i]["time"], close=closes[i],
                mid=mid, up=up, lo=lo, pct_b=pct_b(closes[i], up, lo),
                bw=band_width(mid, up, lo),
                bw_median=statistics.median(_prior_widths(bands, i)),
                level=lowest, extreme=extreme)
    return None


def score(setup: Setup, vix_calm) -> float:
    """Signed conviction in [-0.9, -0.6] or [0.6, 0.9]; the sign is the side.

    Magnitude 0.6, +0.1 if %B is beyond -0.1 / 1.1 (a deep breach), +0.1 if
    the band is at most 0.75 x its median width, +0.1 if vix_calm is True,
    capped at 0.9. These weights are declared, not fitted: nothing here has
    been shown to predict anything."""
    points = 60
    if setup.pct_b < -0.1 or setup.pct_b > 1.1:
        points += 10
    if setup.bw <= 0.75 * setup.bw_median:
        points += 10
    if vix_calm is True:
        points += 10
    return setup.side * min(points, 90) / 100


# ------------------------------------------------------------------ backtest

def _check_exits(exits: str) -> None:
    if exits not in EXITS:
        raise ValueError(f"exits must be one of {EXITS}, got {exits!r}")


def _bar_minutes(bars: list) -> float:
    """Bar size in minutes: the median gap between consecutive bars over the
    last SPACING_BARS bars. The median, not the last gap, so a daily break or
    weekend gap at the end of the series does not read as the bar size."""
    tail = bars[-SPACING_BARS:]
    gaps = [(b["time"] - a["time"]).total_seconds() / 60
            for a, b in zip(tail, tail[1:])]
    return statistics.median(gaps) if gaps else 1.0


def _hold_bars(bars: list) -> int:
    """HOLD_HOURS in bars."""
    return max(1, round(HOLD_HOURS * 60 / max(_bar_minutes(bars), 1)))


def _trade(bars: list, bands: list, i: int, side: int, exits: str, hold: int):
    """Simulate a trade signalled at bar i. Returns (trade, exit_bar) or None
    when there is no entry: the next bar must exist, be the same New York
    date, and the band must have width.

    Entry is the next bar's open. half = mid - lo at the signal bar. stop =
    entry - side x half; target = signal mid ("tool") or entry + side x RR_MIN
    x half ("argus"). Per bar after entry: a New York date change exits at the
    prior bar's close ("eod"); stop is checked before target (so a bar that
    touches both is a loss); the last bar of the hold exits at its close
    ("time"); running out of bars leaves it "open". A gap through a level
    books that level's price, as the tool does."""
    n = len(bars)
    if i + 1 >= n:
        return None
    day = ny_date(bars[i]["time"])
    if ny_date(bars[i + 1]["time"]) != day:
        return None
    mid, _, lo = bands[i]
    half = mid - lo
    if half <= 0:
        return None
    entry = bars[i + 1]["open"]
    stop = entry - side * half
    target = mid if exits == "tool" else entry + side * RR_MIN * half

    exit_px = how = exit_bar = None
    for k in range(i + 1, min(i + 1 + hold, n)):
        b = bars[k]
        if ny_date(b["time"]) != day:
            exit_px, how, exit_bar = bars[k - 1]["close"], "eod", k - 1
            break
        if (side == 1 and b["low"] <= stop) or (side == -1 and b["high"] >= stop):
            exit_px, how, exit_bar = stop, "stop", k
            break
        if (side == 1 and b["high"] >= target) or (side == -1 and b["low"] <= target):
            exit_px, how, exit_bar = target, "target", k
            break
    if how is None:
        if i + 1 + hold > n:
            exit_px, how, exit_bar = bars[-1]["close"], "open", n - 1
        else:
            exit_px, how, exit_bar = bars[i + hold]["close"], "time", i + hold
    trade = {"time": bars[i + 1]["time"], "side": side, "entry": entry,
             "exit": exit_px, "how": how, "pts": side * (exit_px - entry)}
    return trade, exit_bar


def _stats(trades: list, spread: float) -> dict:
    """Roll trades up. Open trades stay in `trades` but not in the numbers.
    profit_factor is on gross points (before the spread)."""
    closed = [t for t in trades if t["how"] != "open"]
    n = len(closed)
    pts = [t["pts"] for t in closed]
    wins = sum(1 for p in pts if p > 0)
    gross_win = sum(p for p in pts if p > 0)
    gross_loss = -sum(p for p in pts if p < 0)
    avg = sum(pts) / n if n else 0.0
    return {
        "n": n,
        "wins": wins,
        "win_rate": wins / n if n else 0.0,
        "avg_pts": avg,
        "net_pts": avg - spread,
        "total_net": sum(pts) - n * spread,
        "profit_factor": (gross_win / gross_loss if gross_loss else 99.0) if n else 0.0,
        "exits": {k: sum(1 for t in closed if t["how"] == k)
                  for k in ("target", "stop", "time", "eod")},
        "trades": trades,
    }


def backtest(bars: list, level: int = 1, spread: float = 0.5,
             exits: str = "tool", vix_calm_at=None) -> dict:
    """Every setup the rule would have taken on these bars, one trade at a
    time (no new entry while one is open), with trailing medians only.

    `vix_calm_at` is an optional callable datetime -> bool | None, used only
    when the level has vix_gate; a setup is skipped when it returns False
    (None, unknown, does not skip). exits is "tool" or "argus" (see _trade).
    n counts closed trades; a trade the data ran out on is listed with
    how="open" and left out of every statistic. win_rate is a fraction; pts
    is side x (exit - entry); net_pts is avg_pts less the spread, and
    total_net is the sum of pts less the spread on every trade. Each trade's
    `time` is its entry bar. Historical frequencies, not a forecast."""
    _check_level(level)
    _check_exits(exits)
    lv = LEVELS[level]
    trades: list = []
    if len(bars) >= START + 2:
        closes = [b["close"] for b in bars]
        bands = bollinger(closes)
        hold = _hold_bars(bars)
        i = START
        while i < len(bars) - 1:
            hit = _admit(bars, closes, bands, i, lv)
            if hit is not None and lv.vix_gate and vix_calm_at is not None \
                    and vix_calm_at(bars[i]["time"]) is False:
                hit = None
            if hit is not None:
                res = _trade(bars, bands, i, hit[0], exits, hold)
                if res is not None:
                    trades.append(res[0])
                    i = max(res[1], i + 1)
                    continue
            i += 1
    return _stats(trades, spread)


def random_baseline(bars: list, n_trades: int, level: int = 1,
                    spread: float = 0.5, exits: str = "tool",
                    seed: int = 0) -> dict:
    """What random entries with the same exits would have done: the control
    argus compares any rule against.

    Picks up to n_trades distinct bars (seeded random.Random(seed)) that are
    inside the level's window with enough history, a random side for each,
    and the same exit geometry from that bar's own bands. Bars are taken in
    time order and any that fall inside an open trade are skipped, so fewer
    than n_trades may be traded. Same return shape as backtest()."""
    _check_level(level)
    _check_exits(exits)
    first, last = LEVELS[level].window
    trades: list = []
    if n_trades > 0 and len(bars) >= START + 2:
        rng = random.Random(seed)
        closes = [b["close"] for b in bars]
        bands = bollinger(closes)
        hold = _hold_bars(bars)
        pool = [i for i in range(START, len(bars) - 1)
                if first <= ny_minutes(bars[i]["time"]) <= last]
        picks = sorted(rng.sample(pool, min(n_trades, len(pool))))
        free_from = 0
        for i in picks:
            side = rng.choice((1, -1))
            if i < free_from:
                continue
            res = _trade(bars, bands, i, side, exits, hold)
            if res is not None:
                trades.append(res[0])
                free_from = max(res[1], i + 1)
    return _stats(trades, spread)
