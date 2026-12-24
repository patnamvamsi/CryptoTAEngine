"""Estimate option spreads from us_options_ohlcv 1m trade bars (see est.py). Writes terms.parquet:
one row per contract-session with the pooled Roll terms needed per bucket."""
import sys, time, numpy as np, pandas as pd
import os; _root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../..")); sys.path.insert(0, os.path.join(_root, "app")); sys.path.insert(0, os.path.join(_root, "../shared"))
from datetime import date, timedelta
from sqlalchemy import text
from data.providers.shared_timescale_provider import SharedTimescaleProvider
from data import us_market
from est import delta, roll_terms, hedged_pairs, gap_to_minute_end

p = SharedTimescaleProvider()
OPT = text("SELECT DISTINCT ON (expiry, \"right\", strike, time) expiry, \"right\", strike::float8, time, open::float8, "
           "high::float8, low::float8, close::float8, volume::float8 FROM us_options_ohlcv WHERE symbol = :s "
           "AND time >= :a AND time < :b AND expiry >= :e0 AND expiry <= :e1 ORDER BY expiry, \"right\", strike, time")
EQ = text("SELECT DISTINCT ON (time) time, high::float8, low::float8, close::float8 FROM us_equity_ohlcv "
          "WHERE symbol = :s AND time >= :a AND time < :b ORDER BY time")

def second_wednesday(y, m):
    d = date(y, m, 1)
    while d.weekday() != 2: d += timedelta(days=1)
    d += timedelta(days=7)
    while not us_market.is_trading_day(d): d += timedelta(days=1)
    return d

out = []
for sym in ("SPY", "QQQ", "IWM"):
    for y in (2015, 2017, 2019, 2021, 2023, 2025):
        for mo in (2, 4, 6, 8, 10, 12):
            d = second_wednesday(y, mo)
            a, b = us_market.session_bounds_utc(d)
            t0 = time.time()
            eq = pd.DataFrame(p._execute(EQ, {"s": sym, "a": a, "b": b}).fetchall(), columns=["t", "h", "l", "c"])
            if len(eq) < 300: print(sym, d, "no underlying"); continue
            eq["m"] = ((pd.to_datetime(eq.t, utc=True).dt.tz_localize(None) - pd.Timestamp(a)).dt.total_seconds() // 60).astype(int)
            S = eq.set_index("m")
            spot = float(eq.c.iloc[0])
            rows = p._execute(OPT, {"s": sym, "a": a, "b": b, "e0": d + timedelta(days=2), "e1": d + timedelta(days=90)}).fetchall()
            f = pd.DataFrame(rows, columns=["expiry", "right", "strike", "t", "o", "h", "l", "c", "v"])
            f["m"] = ((pd.to_datetime(f.t, utc=True).dt.tz_localize(None) - pd.Timestamp(a)).dt.total_seconds() // 60).astype(int)
            f = f[f.m.isin(S.index)]
            s2 = float(np.var(np.diff(S.c.to_numpy())))
            n_c = 0
            for (e, r, k), g in f.groupby(["expiry", "right", "strike"], sort=False):
                if len(g) < 15: continue
                m = g.m.to_numpy(); c = g.c.to_numpy(); Sc = S.c.reindex(m).to_numpy()
                dO, dS, _ = hedged_pairs(m, c, Sc)
                if len(dO) < 10: continue
                beta = delta(dO, dS)
                t = roll_terms(m, c, Sc, beta)
                if not len(t): continue
                x = beta * beta * s2 * gap_to_minute_end(len(m) / len(S))
                otm = (k / spot - 1) if r == "C" else (1 - k / spot)
                out.append(dict(sym=sym, day=d, year=y, dte=(e - d).days, right=r, strike=k, otm=otm,
                                premium=float(np.median(c)), minutes=len(m), volume=float(g.v.sum()), beta=beta,
                                n=len(t), sum_t=float(t.sum()), sum_x=float(x * len(t))))
                n_c += 1
            print(sym, d, "contracts", n_c, "rows", len(f), round(time.time() - t0, 1), "s", flush=True)
pd.DataFrame(out).to_parquet("terms.parquet")
print("done", len(out))
