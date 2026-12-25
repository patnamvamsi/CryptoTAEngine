"""Pre-registered test (README.md): time-series momentum on 21 ETFs. No ledger write.

Usage: python etf_trend.py [cache.pkl]   (the cache, if given and present, skips the DB load)
"""
import os, sys
from datetime import datetime
_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
sys.path.insert(0, os.path.join(_root, "app")); sys.path.insert(0, os.path.join(_root, "../shared"))
import numpy as np
import pandas as pd

CLASSES = {"equity": "SPY IWM EFA EEM EWJ", "bonds": "SHY IEF TLT TIP LQD HYG", "real_estate": "VNQ",
           "commodities": "GLD SLV USO UNG DBC DBA", "currencies": "UUP FXE FXY"}
UNIVERSE = [s for v in CLASSES.values() for s in v.split()]
FIRST_SIGNAL, END = pd.Timestamp("2008-04-30"), pd.Timestamp("2026-12-24")
PRIMARY = (pd.Timestamp("2013-01-02"), END)
EARLY = (pd.Timestamp("2008-05-02"), pd.Timestamp("2012-12-31"))
LOOKBACK, COM, VOL_TARGET, GROSS_MAX = 252, 60, 0.10, 2.0
COST, MARGIN_SPREAD, BORROW_FEE, CAPITAL = 0.0005, 0.01, 0.01, 100_000.0
BOOT_N, BOOT_BLOCK, BOOT_SEED = 10_000, 21, 20261225


def load(cache=None):
    if cache and os.path.exists(cache):
        return pd.read_pickle(cache)
    from data.providers.shared_timescale_provider import SharedTimescaleProvider
    from market.bars import BarRequest, load_bars
    p = SharedTimescaleProvider()
    closes = pd.concat({s: load_bars(BarRequest("us_equity", s, "1d", datetime(2006, 1, 1),
                                                datetime(2026, 12, 25)), p)["close"] for s in UNIVERSE}, axis=1)
    rates = pd.Series(dict(p.us_rates(pd.Timestamp("2005-12-01"), pd.Timestamp("2026-12-31"), "US3M")))
    rates.index = pd.to_datetime(rates.index)
    data = {"closes": closes.astype(float), "us3m": rates.astype(float)}
    if cache:
        pd.to_pickle(data, cache)
    return data


def weights(r, rf, t, long_only=False):
    """Target weights from data up to and including session t."""
    i = r.index.get_loc(t)
    win = r.iloc[i - LOOKBACK + 1:i + 1]
    ex = np.log1p(win).sub(rf.loc[win.index], axis=0).sum()
    s = np.sign(ex)
    if long_only:
        s = s.clip(lower=0)
    e = r.iloc[:i + 1].sub(rf.iloc[:i + 1], axis=0)
    sigma = e.ewm(com=COM, min_periods=COM).std().iloc[-1] * np.sqrt(252)
    raw = (s / sigma).fillna(0.0)
    if (raw == 0).all():
        return raw
    cov = win.cov().to_numpy() * 252
    vol = float(np.sqrt(raw.to_numpy() @ cov @ raw.to_numpy()))
    w = raw * (VOL_TARGET / vol)
    gross = w.abs().sum()
    return w * (GROSS_MAX / gross) if gross > GROSS_MAX else w


def simulate(r, rf, cost=COST, long_only=False):
    sess = r.index[(r.index >= FIRST_SIGNAL) & (r.index <= END)]
    month_end = [d for d, n in zip(sess[:-1], sess[1:]) if d.month != n.month]
    trade_on = {sess[sess.get_loc(d) + 1]: d for d in month_end if sess.get_loc(d) + 1 < len(sess)}
    h = pd.Series(0.0, index=r.columns)
    cash, eq = CAPITAL, CAPITAL
    rows, contrib, gross, turnover = [], [], [], 0.0
    for d in sess[1:]:
        rd, f = r.loc[d].fillna(0.0), rf.loc[d]
        pnl = h * rd
        carry = cash * (f if cash >= 0 else f + MARGIN_SPREAD / 252) - BORROW_FEE / 252 * h.clip(upper=0).abs().sum()
        h = h + pnl
        cash += carry
        prev, eq = eq, float(h.sum() + cash)
        c = 0.0
        if d in trade_on:
            target = weights(r, rf, trade_on[d], long_only) * eq
            traded = float((target - h).abs().sum())
            c = cost * traded
            turnover += traded / eq
            h = target
            cash = eq - c - float(h.sum())
            eq -= c
        rows.append((d, eq / prev - 1, f))
        contrib.append((pnl / prev).rename(d))
        gross.append(float(h.abs().sum() / eq))
    out = pd.DataFrame(rows, columns=["date", "ret", "rf"]).set_index("date")
    out["ex"] = out["ret"] - out["rf"]
    years = len(out) / 252
    return out, pd.DataFrame(contrib), float(np.mean(gross)), turnover / years


def sharpe(x):
    x = np.asarray(x)
    return float(x.mean() / x.std(ddof=1) * np.sqrt(252))


def mdd(ret):
    eq = np.cumprod(1 + np.asarray(ret))
    return float((eq / np.maximum.accumulate(eq) - 1).min())


def stationary_bootstrap_p(x, n=BOOT_N, block=BOOT_BLOCK, seed=BOOT_SEED):
    """Politis-Romano stationary bootstrap of the Sharpe; p = share of resampled Sharpes <= 0."""
    x = np.asarray(x)
    T, rng, out = len(x), np.random.default_rng(seed), []
    for _ in range(0, n, 500):
        m = min(500, n - len(out))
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


def window(df, w):
    return df[(df.index >= w[0]) & (df.index <= w[1])]


def describe(name, d):
    ann = (1 + d["ret"]).prod() ** (252 / len(d)) - 1
    print(f"  {name:34} sessions {len(d):5}  ann return {ann:7.2%}  excess Sharpe {sharpe(d['ex']):5.2f}  "
          f"vol {d['ret'].std() * np.sqrt(252):6.2%}  max DD {mdd(d['ret']):7.2%}")


def main():
    data = load(sys.argv[1] if len(sys.argv) > 1 else None)
    closes = data["closes"][UNIVERSE]
    r = closes.pct_change()
    rf = (data["us3m"].reindex(r.index.union(data["us3m"].index)).ffill().reindex(r.index) / 100 / 252)
    print("rates last", data["us3m"].index.max().date(), "closes last", closes.index.max().date())

    base, contrib, g, to = simulate(r, rf)
    prim = window(base, PRIMARY)
    sr = sharpe(prim["ex"])
    p, lo5 = stationary_bootstrap_p(prim["ex"].to_numpy())
    print("\nPRIMARY (2013-01-02 .. 2026-12-24, 5 bp)")
    describe("trend book", prim)
    print(f"  bootstrap: one-sided p = {p:.4f}, 5th percentile Sharpe {lo5:.2f}")
    verdict = "PASS" if sr > 0 and p < 0.05 else "FAIL"
    print(f"  VERDICT: {verdict}")

    print("\nREPORTED (not part of the verdict)")
    describe("trend 2008-05..2012-12", window(base, EARLY))
    describe("trend full 2008-05..2026-12", base)
    print(f"  mean gross exposure {g:.2f}, turnover {to:.1f}x equity a year")
    hi, *_ = simulate(r, rf, cost=0.0015)
    describe("trend primary, 15 bp", window(hi, PRIMARY))
    lo, *_ = simulate(r, rf, long_only=True)
    describe("long/flat primary", window(lo, PRIMARY))
    describe("long/flat full", lo)

    print("\n  contribution by asset class (sum of daily P&L / prior equity, per year)")
    for k, v in CLASSES.items():
        cols = v.split()
        a, b = window(contrib, PRIMARY)[cols].sum(1), window(contrib, EARLY)[cols].sum(1)
        print(f"    {k:12} primary {a.sum() / (len(a) / 252):7.2%}/yr   2008-12 {b.sum() / (len(b) / 252):7.2%}/yr")

    print("\n  calendar-year return of the trend book (and SPY total return)")
    spy = r["SPY"].reindex(base.index)
    for y, grp in base.groupby(base.index.year):
        print(f"    {y}  trend {(1 + grp['ret']).prod() - 1:7.2%}   SPY {(1 + spy[grp.index]).prod() - 1:7.2%}")

    xs = (spy - base["rf"])
    for name, w in (("primary", PRIMARY), ("full", (base.index[0], END))):
        a, b = window(xs.to_frame("x"), w)["x"], window(base, w)["ex"]
        combo = 0.8 * a + 0.2 * b
        print(f"\n  {name}: corr(trend, SPY) daily {np.corrcoef(a, b)[0, 1]:.2f}, monthly "
              f"{np.corrcoef((1 + a).groupby(a.index.to_period('M')).prod(), (1 + b).groupby(b.index.to_period('M')).prod())[0, 1]:.2f}")
        print(f"    SPY alone excess Sharpe {sharpe(a):.2f}, max DD {mdd(a + window(base, w)['rf']):.2%}")
        print(f"    80% SPY + 20% trend excess Sharpe {sharpe(combo):.2f}, max DD {mdd(combo + window(base, w)['rf']):.2%}")


if __name__ == "__main__":
    main()
