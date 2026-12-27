"""Turn the raw daily bars (scripts/build_us_daily.py) into a long table of daily total returns
per *entity*, for cross-sectional research. Read-only on market_data (corporate actions).

Rules (interpretations, logged in PROGRESS):
- Entity: a symbol's bars split at gaps of more than GAP_DAYS (90) calendar days, and at gaps
  of more than 20 days across which the close moves more than 2x either way with no recorded
  split in the gap (ticker switch or relisting). Tickers are reused (WB was Wachovia to 2008,
  Weibo from 2014): each run of bars is its own entity, named SYMBOL, SYMBOL#2, ... in date
  order. A switch without a gap is not caught (BNY: a $10 fund until BNY Mellon took the
  ticker on 2026-02-09).
- Recorded splits and dividends (us_corporate_actions, Yahoo) are applied only when their
  ex-date falls inside the entity's dates (us_market.adjust_for_actions, anchored at the
  entity's last bar), so a later company's actions never touch an earlier one. A recorded split
  is applied only if the raw closes jump by about its ratio on the ex-date (log-closer to the
  ratio than to 1): Yahoo's history for a re-used ticker can belong to another company (T is
  SBC's history, applied to AT&T Corp prices it made +100% days in 1993 and 1998; HON is
  AlliedSignal's, on old Honeywell prices).
- Yahoo is authoritative where it knows the company: for a symbol in us_corporate_actions_fetch,
  the symbol's LAST entity from its first recorded action on ("empty" status: the whole last
  entity; SNAP, OKTA, ZS have no actions), and after the last recorded split the raw closes
  reject, gets no inferred splits. A big move there is real.
- Elsewhere (delisted names Yahoo does not know, earlier holders of a ticker, dates before
  Yahoo's coverage) a close-to-close move within 6% of a split ratio is treated as an
  unrecorded split: the day's return is close x ratio / previous close - 1. Only ratios that
  were mostly splits among liquid names (previous close >= $10, 20-day median dollar volume
  >= $5m) in the Yahoo-covered ranges are inferred (measured 2026-12-27): forward 2:1, 3:1,
  4:1 (within 6%: 952 recorded splits vs 278 real moves; 3% -> 6% adds 174 splits vs 99 moves,
  6% -> 10% adds 63 vs 134) and reverse 1:4 and beyond (59 vs 30). Not 3:2 either way
  (within 3%, forward 183 recorded vs 392 real, reverse 1 vs 141) or reverse 1:2 / 1:3 (20
  vs 25, 9 vs 12). Share-volume confirmation was measured and separates poorly (forward 3:2:
  keeps 45% of splits, accepts 25% of real moves), so it is not used. Close-to-close, not the
  open gap (probable_splits), because the first minute is sometimes a bad print at twice the
  price (LEH 2002-08-06, WB 2002-07-10). Forward splits stop at 4:1: a -95% day matches 20:1
  but is a crash (LEH 2008-09-15). Misses: a split day with a large move of its own (MOT 3:1
  on 2000-06-02 closed 11% above prev/3, so it stays a -63% day), and ticker switches without
  a 90-day gap (HON 1999-12-02 -47%: Honeywell Inc to AlliedSignal).
- Bad prints: the daily close is the session's last minute bar, which is sometimes a bad tick
  (NVR 2008-06-11 at 0.01 between 531 and 511; MAM 2008-01-18 at 199,999.99; EXDS's last bars,
  2-3 minutes each, at 100 after 0.14). A day whose move (after split handling) exceeds 50%
  either way is treated as a bad close when the next day undoes it to within 15%, or when the
  bar has fewer than 10 minutes with trades: its return is carried into the next day's (so the
  compounded return is unchanged across a good-to-good stretch), and dropped on an entity's
  last bar. Counted as bad_prints.
- Delisted names without Yahoo records also lack dividends: their returns are price-only.
- ret on an entity's first bar is NaN. dollar_volume is raw (sum of minute close x volume).

Output columns: date, entity, symbol, close (raw), ret, dollar_volume, n.
"""
import os, sys
_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_root, "app")); sys.path.insert(0, os.path.join(_root, "../shared"))
import glob
from collections import defaultdict
import numpy as np
import pandas as pd

GAP_DAYS = 90
SWITCH_GAP_DAYS, SWITCH_MOVE = 20, 2.0
INFER_FORWARD = (2, 3, 4)          # price falls by the ratio
INFER_REVERSE_MIN = 4              # price rises by the ratio: 1:4 and beyond
INFER_TOLERANCE = 0.06
BAD_MOVE, BAD_UNDO, THIN_MINUTES = 1.5, 1.15, 10
DEFAULT_DIR = os.path.join(_root, "data", "us_daily")


def load_raw(directory=DEFAULT_DIR, columns=None):
    files = sorted(glob.glob(os.path.join(directory, "part-*.parquet")))
    if not files:
        raise FileNotFoundError(f"no part files in {directory}")
    return pd.concat((pd.read_parquet(f, columns=columns) for f in files), ignore_index=True)


def load_actions():
    """symbol -> [(ex_date, action, ratio, amount)], and symbol -> date Yahoo's coverage starts
    (first recorded action; None for a fetched symbol with no actions = all of its last entity)."""
    from sqlalchemy import create_engine, text
    from core.config import settings
    eng = create_engine(settings.TIMESCALE_URL)
    with eng.connect() as c:
        rows = c.execute(text("SELECT symbol, ex_date, action, ratio, amount FROM us_corporate_actions")).fetchall()
        fetched = c.execute(text("SELECT symbol, status FROM us_corporate_actions_fetch")).fetchall()
    out = defaultdict(list)
    for s, ex, kind, ratio, amount in rows:
        out[s].append((ex, kind, ratio, amount))
    coverage = {}
    for s, status in fetched:
        coverage[s] = min(pd.Timestamp(a[0]) for a in out[s]) if out.get(s) else None
    return out, coverage


def split_entities(g: pd.DataFrame, actions=()):
    """Yield (entity_name, frame) for one symbol's bars sorted by date: a new entity after a gap
    of more than GAP_DAYS, or after a gap of more than SWITCH_GAP_DAYS across which the close
    moves by more than SWITCH_MOVE either way with no recorded split inside the gap (a ticker
    switch or relisting: ADP 2000-10 -> 2000-12, MS 2005-12 -> 2006-01, CIT 2009-11 -> 2009-12)."""
    days = g["date"].diff().dt.days.fillna(0).to_numpy()
    move = np.abs(np.log((g["close"] / g["close"].shift(1)).to_numpy()))
    splits = [pd.Timestamp(a[0]) for a in actions if a[1] == "split"]
    dates = g["date"].to_numpy()
    cut = days > GAP_DAYS
    for i in np.flatnonzero((days > SWITCH_GAP_DAYS) & ~cut & (move > np.log(SWITCH_MOVE))):
        lo, hi = pd.Timestamp(dates[i - 1]), pd.Timestamp(dates[i])
        if not any(lo < ex <= hi for ex in splits):
            cut[i] = True
    seg = np.cumsum(cut)
    sym = g["symbol"].iloc[0]
    for k in np.unique(seg):
        yield (sym if k == 0 else f"{sym}#{k + 1}"), g[seg == k]


def entity_returns(f: pd.DataFrame, actions, covered_from=False):
    """Daily total returns of one entity. ``covered_from``: False = Yahoo does not cover it
    (infer splits anywhere), None = covered throughout (infer nothing), a Timestamp = covered
    from that date on (infer only before it)."""
    from data import us_market as um
    bars = f.set_index("date")[["open", "high", "low", "close", "volume"]]
    first, last = bars.index[0].date(), bars.index[-1].date()
    raw_cc = bars["close"] / bars["close"].shift(1)
    acts, rejected = [], []
    for a in actions:
        ex = pd.Timestamp(a[0])
        if not (first < ex.date() <= last):
            continue
        if a[1] == "split" and a[2] and float(a[2]) > 0 and float(a[2]) != 1:
            on = raw_cc[raw_cc.index >= ex]
            jump = 1 / on.iloc[0] if len(on) and np.isfinite(on.iloc[0]) and on.iloc[0] > 0 else None
            if jump is None or abs(np.log(jump)) < abs(np.log(float(a[2]))) / 2:
                rejected.append(ex)
                continue
        acts.append(a)
    if rejected and covered_from is not False:
        after = max(rejected) + pd.Timedelta(days=1)
        covered_from = after if covered_from is None else max(covered_from, after)
    adj, applied = um.adjust_for_actions(bars, acts, bars.index[-1]) if acts else (bars, [])
    ret = adj["close"].pct_change()
    recorded = {a["ex_date"] for a in applied if a["action"] == "split"}
    gross = (1 + ret).to_numpy()
    fixes = 0
    if covered_from is None:
        return ret, fixes, len(rejected)
    tol = INFER_TOLERANCE
    for i in np.flatnonzero(np.isfinite(gross) & (gross > 0) & ((gross < 1 / 1.4) | (gross > 1.4))):
        day = ret.index[i]
        if covered_from is not False and day >= covered_from:
            continue
        if day.date().isoformat() in recorded:
            continue
        if gross[i] < 1:
            r = min(INFER_FORWARD, key=lambda x: abs(1 / gross[i] / x - 1))
            if abs(1 / gross[i] / r - 1) <= tol:
                ret.iloc[i] = gross[i] * r - 1; fixes += 1
        else:
            r = min(um.SPLIT_RATIOS, key=lambda x: abs(gross[i] / x - 1))
            if r >= INFER_REVERSE_MIN and abs(gross[i] / r - 1) <= tol:
                ret.iloc[i] = gross[i] / r - 1; fixes += 1
    return ret, fixes, len(rejected)


def clean_bad_prints(ret: pd.Series, n: np.ndarray):
    """Carry the return of a bad close into the next day (see module doc). Returns (ret, count)."""
    g = (1 + ret).to_numpy(copy=True)
    out = ret.to_numpy(copy=True)
    carry, bad = 1.0, 0
    lim, undo = np.log(BAD_MOVE), np.log(BAD_UNDO)
    for i in range(len(g)):
        if not np.isfinite(g[i]) or g[i] <= 0:      # first bar (NaN) or a -100% day: left as is
            continue
        x = g[i] * carry
        nxt = g[i + 1] if i + 1 < len(g) else np.nan
        undone = np.isfinite(nxt) and nxt > 0 and abs(np.log(x * nxt)) < undo
        if abs(np.log(x)) > lim and (n[i] < THIN_MINUTES or undone):
            out[i] = 0.0; carry = x; bad += 1
        else:
            out[i] = x - 1; carry = 1.0
    return pd.Series(out, index=ret.index), bad


def build_panel(raw: pd.DataFrame, actions, coverage=None) -> tuple:
    coverage = coverage or {}
    raw = raw.sort_values(["symbol", "date"])
    parts, n_ent, n_fix, n_rej, n_bad = [], 0, 0, 0, 0
    for sym, g in raw.groupby("symbol", sort=False):
        ents = list(split_entities(g, actions.get(sym, [])))
        for j, (name, f) in enumerate(ents):
            if len(f) < 2:
                continue
            covered = coverage[sym] if sym in coverage and j == len(ents) - 1 else False
            ret, fixes, rej = entity_returns(f, actions.get(sym, []), covered)
            ret, bad = clean_bad_prints(ret, f["n"].to_numpy())
            n_ent += 1; n_fix += fixes; n_rej += rej; n_bad += bad
            parts.append(pd.DataFrame({"date": f["date"].to_numpy(), "entity": name, "symbol": sym,
                                       "close": f["close"].to_numpy(), "ret": ret.to_numpy(),
                                       "dollar_volume": f["dollar_volume"].to_numpy(), "n": f["n"].to_numpy()}))
    panel = pd.concat(parts, ignore_index=True)
    panel["entity"] = panel["entity"].astype("category"); panel["symbol"] = panel["symbol"].astype("category")
    return panel, {"entities": n_ent, "unrecorded_split_fixes": n_fix, "recorded_splits_rejected": n_rej, "bad_prints": n_bad}


if __name__ == "__main__":
    import time
    src = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DIR
    dst = sys.argv[2] if len(sys.argv) > 2 else os.path.join(src, "panel.parquet")
    t0 = time.time()
    raw = load_raw(src)
    panel, info = build_panel(raw, *load_actions())
    panel.to_parquet(dst, index=False)
    print(f"{len(raw)} bars -> {len(panel)} rows, {info}, {time.time() - t0:.0f}s -> {dst}")
