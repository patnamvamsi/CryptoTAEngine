"""Pre-registered test (README.md): 12-1 momentum, top decile of a point-in-time top-1000
US universe vs the equal-weight universe. No ledger write.

Usage: python xs_momentum.py [panel.parquet] [--checks]   (--checks: data checks only, no signal)
"""
import os, sys
_here = os.path.dirname(os.path.abspath(__file__))
_root = os.path.abspath(os.path.join(_here, "../../.."))
sys.path.insert(0, os.path.join(_root, "app")); sys.path.insert(0, os.path.join(_root, "../shared"))
import re
import numpy as np
import pandas as pd

UNIVERSE_N, DECILE, MIN_PRICE, MIN_HIST, MIN_OBS = 1000, 0.10, 5.0, 273, 200
LOOK, SKIP, DV_WIN = 252, 21, 63
COST, BORROW = 0.0010, 0.01
FIRST_REBAL, END = pd.Timestamp("1993-12-31"), pd.Timestamp("2026-03-31")
PERIODS = {"1994-2008": ("1994-01-01", "2008-12-31"), "2009-2026": ("2009-01-01", "2026-03-31"),
           "2013-2026": ("2013-01-01", "2026-03-31")}
BOOT_N, BOOT_BLOCK, BOOT_SEED = 10_000, 21, 20261226


PANEL_PATH = os.path.join(_root, "data", "us_daily", "panel.parquet")


def load_panel(path):
    global PANEL_PATH
    PANEL_PATH = path
    p = pd.read_parquet(path, columns=["date", "entity", "symbol", "close", "ret", "dollar_volume"])
    p["date"] = pd.to_datetime(p["date"])
    p["entity"] = p["entity"].astype(str)
    return p[p["date"] <= END].sort_values(["entity", "date"]).reset_index(drop=True)


def month_ends(dates):
    d = pd.Series(sorted(dates.unique()))
    return d.groupby(d.dt.to_period("M")).max().tolist()


def features(p):
    """Per-row features using only that entity's bars up to the row (sessions = its own bars)."""
    g = p.groupby("entity", sort=False)
    p["hist"] = g.cumcount() + 1
    p["dv63"] = g["dollar_volume"].transform(lambda s: s.rolling(DV_WIN, min_periods=DV_WIN).mean())
    lr = np.log1p(p["ret"].clip(lower=-0.999)).fillna(0.0)
    p["_cl"] = lr.groupby(p["entity"], sort=False).cumsum()
    p["_cn"] = p["ret"].notna().astype(int).groupby(p["entity"], sort=False).cumsum()
    g = p.groupby("entity", sort=False)
    a_cl, b_cl = g["_cl"].shift(SKIP), g["_cl"].shift(LOOK)
    a_cn, b_cn = g["_cn"].shift(SKIP), g["_cn"].shift(LOOK)
    p["signal"] = np.exp(a_cl - b_cl) - 1
    p["obs"] = a_cn - b_cn
    return p.drop(columns=["_cl", "_cn"])


LISTS = os.path.join(_here, "nasdaqtrader")      # Nasdaq Trader symbol directory, created 2026-12-24
TEST_RE = re.compile(r"TEST|^Z[A-Z]ZZ\.?T$")
NOT_COMMON_RE = re.compile(r"[-$+=~^/]|\.(PR[A-Z]?|P|WI|WD|U|W|WS|WT|R|RT)$|^[A-Z]{3,}PR[A-Z]$")
NOT_COMMON_NAME_RE = re.compile(r"\b(Warrants?|Rights?|Units?|Preferred|Notes due|Debentures)\b", re.I)


def _lists():
    nl = pd.read_csv(os.path.join(LISTS, "nasdaqlisted.txt"), sep="|", dtype=str).iloc[:-1]
    ol = pd.read_csv(os.path.join(LISTS, "otherlisted.txt"), sep="|", dtype=str).iloc[:-1]
    sym = pd.concat([nl["Symbol"], ol["ACT Symbol"]]).str.strip()
    name = pd.concat([nl["Security Name"], ol["Security Name"]]).fillna("")
    etf = pd.concat([nl["ETF"], ol["ETF"]]) == "Y"
    test = pd.concat([nl["Test Issue"], ol["Test Issue"]]) == "Y"
    key = sym.str.replace(".", "", regex=False)
    return (set(key[test]), set(key[etf]), set(key[name.str.contains(NOT_COMMON_NAME_RE)]))


def ineligible(p):
    """entity -> reason, for entities that are not common stock (C: test issues, preferreds,
    units, warrants, rights, when-issued; D: ETFs/ETNs). Listing flags describe today's holder
    of a ticker, so ETF and security-name flags apply only to a symbol's last entity."""
    test, etf, other = _lists()
    # last entity of each symbol over ALL the data, not only up to END (UN was Unilever to 2020;
    # a 2x ETF took the ticker in 2026-07)
    full = pd.read_parquet(PANEL_PATH, columns=["entity", "symbol"]).drop_duplicates()
    full["k"] = full["entity"].astype(str).str.extract(r"#(\d+)$")[0].fillna(1).astype(int)
    last_ent = set(full.sort_values("k").groupby("symbol", observed=True)["entity"].last().astype(str))
    ent = p.groupby("entity", observed=True)["symbol"].first()
    out = {}
    for e, sym in ent.items():
        s = str(sym); key = s.replace(".", "")
        is_last = e in last_ent
        if key in test or TEST_RE.search(s):
            out[e] = "test issue"
        elif NOT_COMMON_RE.search(s) and not re.fullmatch(r"[A-Z]{1,5}", s):
            out[e] = "preferred/unit/warrant/right/when-issued (symbol)"
        elif is_last and key in etf:
            out[e] = "ETF (listing)"
        elif is_last and key in other:
            out[e] = "preferred/unit/warrant/right (listing name)"
    return out


def selections(p, rebal, bad=frozenset()):
    rows = p[p["date"].isin(rebal) & ~p["entity"].isin(bad)]
    ok = rows[(rows["close"] >= MIN_PRICE) & (rows["hist"] >= MIN_HIST) & (rows["obs"] >= MIN_OBS)
              & rows["dv63"].notna() & rows["signal"].notna()]
    out = {}
    for d, x in ok.groupby("date"):
        u = x.nlargest(UNIVERSE_N, "dv63")
        k = int(round(len(u) * DECILE))
        s = u.sort_values("signal")
        out[d] = {"universe": u["entity"].tolist(), "winners": s["entity"].iloc[-k:].tolist(),
                  "losers": s["entity"].iloc[:k].tolist()}
    return out


def simulate(R, sel, key, cost=COST):
    """Equal weight at each rebalance, traded at the close of the next session, weights drift.
    R: wide daily returns (NaN -> 0: a missing or delisted name holds its last price)."""
    dates = R.index
    rebal = sorted(d for d in sel if d >= FIRST_REBAL)
    trade_days = {dates[dates.get_loc(d) + 1]: d for d in rebal if dates.get_loc(d) + 1 < len(dates)}
    cols = {c: i for i, c in enumerate(R.columns)}
    Rv = np.nan_to_num(R.to_numpy(), nan=0.0)
    w = np.zeros(R.shape[1])
    out = np.zeros(len(dates))
    turnover, started, names = [], False, []
    for t, d in enumerate(dates):
        if started:
            gross = w * (1 + Rv[t])
            v = gross.sum() + (1 - w.sum())          # cash (delisted proceeds) earns 0 here
            out[t] = v - 1
            w = gross / v
        if d in trade_days:
            target = np.zeros_like(w)
            members = [cols[e] for e in sel[trade_days[d]][key] if e in cols]
            target[members] = 1.0 / len(members)
            tv = np.abs(target - w).sum()
            if started:
                out[t] = (1 + out[t]) * (1 - cost * tv) - 1
            turnover.append(tv); names.append(len(members))
            w, started = target, True
    s = pd.Series(out, index=dates)
    first = min(trade_days)
    return s[s.index > first], float(np.sum(turnover[1:]) / (len(turnover[1:]) / 12)) if len(turnover) > 1 else 0.0, names


def ann_ratio(x):
    x = np.asarray(x)
    return float(x.mean() / x.std(ddof=1) * np.sqrt(252))


def mdd(ret):
    eq = np.cumprod(1 + np.asarray(ret))
    return float((eq / np.maximum.accumulate(eq) - 1).min())


def stationary_bootstrap_p(x, n=BOOT_N, block=BOOT_BLOCK, seed=BOOT_SEED):
    x = np.asarray(x)
    T, rng, out = len(x), np.random.default_rng(seed), []
    while len(out) < n:
        m = min(250, n - len(out))
        idx = np.empty((m, T), dtype=np.int64)
        idx[:, 0] = rng.integers(0, T, m)
        new = rng.random((m, T)) < 1.0 / block
        starts = rng.integers(0, T, (m, T))
        for t in range(1, T):
            idx[:, t] = np.where(new[:, t], starts[:, t], (idx[:, t - 1] + 1) % T)
        s = x[idx]
        out.extend(s.mean(1) / s.std(1, ddof=1) * np.sqrt(252))
    out = np.array(out)
    return float((out <= 0).mean()), float(np.percentile(out, 5))


def rates(index):
    from data.providers.shared_timescale_provider import SharedTimescaleProvider
    r = pd.Series(dict(SharedTimescaleProvider().us_rates(pd.Timestamp("1991-12-01"), END + pd.Timedelta(days=1), "US3M")))
    r.index = pd.to_datetime(r.index)
    return r.reindex(r.index.union(index)).ffill().reindex(index) / 100 / 252


def checks(p, sel, bad, rebal):
    last = p.groupby("entity")["date"].max()
    print("excluded entities by reason:", pd.Series(bad).value_counts().to_dict())
    sel_all = selections(p, rebal)
    gone = pd.Series([e for d, v in sel_all.items() for e in v["universe"] if e in bad])
    print(f"universe member-months the exclusions remove: {len(gone):,} of {sum(len(v['universe']) for v in sel_all.values()):,}; "
          f"top: {gone.value_counts().head(15).to_dict()}")
    print(f"panel rows {len(p):,}, entities {p['entity'].nunique():,}, {p['date'].min().date()} -> {p['date'].max().date()}")
    sizes = pd.Series({d: len(v["universe"]) for d, v in sel.items()})
    print(f"rebalances {len(sizes)}, universe size min {sizes.min()} median {sizes.median():.0f}")
    members = pd.Series([e for v in sel.values() for e in v["universe"]]).unique()
    died = (last.reindex(members) < END - pd.Timedelta(days=30)).mean()
    print(f"distinct universe members {len(members):,}; share whose last bar is more than 30 days before {END.date()}: {died:.1%}")
    for y in (1994, 2000, 2008, 2016, 2026):
        d = max(k for k in sel if k.year == y)
        print(f"  {d.date()} universe sample: {', '.join(sel[d]['universe'][:12])}")
    jump = (p["ret"] > 2.0).astype(int).groupby(p["entity"], sort=False).cumsum()
    g = jump.groupby(p["entity"], sort=False)
    p["_jumps"] = g.shift(SKIP) - g.shift(LOOK)
    w = p.set_index(["date", "entity"])["_jumps"]
    picks = [(d, e) for d, v in sel.items() for e in v["winners"]]
    hit = w.reindex(picks).fillna(0) > 0
    print(f"winner picks whose signal window holds a day above +200%: {int(hit.sum())} of {len(picks):,}; "
          f"examples: {[f'{e} {d.date()}' for (d, e) in hit[hit].index[:12]]}")
    p.drop(columns="_jumps", inplace=True)
    r = p[p["entity"].isin(members)]["ret"]
    print(f"universe-member daily returns: |ret| > 50% on {int((r.abs() > 0.5).sum())} rows of {r.notna().sum():,}; "
          f"max {r.max():.2f}, min {r.min():.2f}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = args[0] if args else PANEL_PATH
    p = features(load_panel(path))
    rebal = [d for d in month_ends(p["date"]) if d >= FIRST_REBAL]
    bad = ineligible(p)
    sel = selections(p, rebal, frozenset(bad))
    if "--checks" in sys.argv:
        checks(p, sel, bad, rebal)
        return
    members = sorted({e for v in sel.values() for k in ("universe",) for e in v[k]} | {"SPY"})
    R = p[p["entity"].isin(members)].pivot(index="date", columns="entity", values="ret").sort_index()
    rf = rates(R.index)
    win, to_w, n_w = simulate(R, sel, "winners")
    bench, to_b, n_b = simulate(R, sel, "universe")
    los, *_ = simulate(R, sel, "losers")
    idx = win.index
    active = (win - bench).loc[idx]
    ir = ann_ratio(active)
    pval, lo5 = stationary_bootstrap_p(active.to_numpy())
    print(f"PRIMARY {idx[0].date()} .. {idx[-1].date()} ({len(idx)} sessions), 10 bp")
    print(f"  winners {np.mean(n_w):.0f} names, benchmark {np.mean(n_b):.0f}; turnover/yr winners {to_w:.1f}x, benchmark {to_b:.1f}x")
    print(f"  active return {active.mean() * 252:.2%}/yr, tracking error {active.std() * np.sqrt(252):.2%}, IR {ir:.2f}")
    print(f"  bootstrap one-sided p = {pval:.4f}, 5th percentile IR {lo5:.2f}")
    print("  VERDICT:", "PASS" if ir > 0 and pval < 0.05 else "FAIL")

    print("\nREPORTED (not part of the verdict)")
    rfv = rf.loc[idx]
    spy = R["SPY"].reindex(idx).fillna(0.0)
    ls = (win - los - BORROW / 252).loc[idx]
    for name, (a, b) in [("full", (idx[0], idx[-1]))] + list(PERIODS.items()):
        m = (idx >= pd.Timestamp(a)) & (idx <= pd.Timestamp(b))
        print(f"  {name:10} active {active[m].mean() * 252:6.2%}/yr IR {ann_ratio(active[m]):5.2f} | "
              f"Sharpe over T-bills: winners {ann_ratio(win[m] - rfv[m]):.2f}, benchmark {ann_ratio(bench[m] - rfv[m]):.2f}, "
              f"SPY {ann_ratio(spy[m] - rfv[m]):.2f} | long-short {ls[m].mean() * 252:6.2%}/yr Sharpe {ann_ratio(ls[m]):.2f}")
    print(f"  max DD: winners {mdd(win):.1%}, benchmark {mdd(bench):.1%}, long-short {mdd(ls):.1%}")
    w25, *_ = simulate(R, sel, "winners", cost=0.0025)
    b25, *_ = simulate(R, sel, "universe", cost=0.0025)
    print(f"  costs at 25 bp: IR {ann_ratio((w25 - b25).loc[idx]):.2f}")
    print("\n  calendar year: winners / benchmark / active / long-short / SPY")
    for y, grp in active.groupby(idx.year):
        i = grp.index
        f = lambda s: (1 + s.loc[i]).prod() - 1
        print(f"    {y}  {f(win):7.1%} {f(bench):7.1%} {f(win) - f(bench):7.1%} {f(ls):7.1%} {f(spy):7.1%}")


if __name__ == "__main__":
    main()
