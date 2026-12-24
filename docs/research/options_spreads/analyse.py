import numpy as np, pandas as pd
f = pd.read_parquet("terms.parquet")
f["period"] = pd.cut(f.year, [2014, 2018, 2022, 2026], labels=["2015-17", "2019-21", "2023-25"])
f["money"] = pd.cut(f.otm, [-0.05, -0.01, 0.01, 0.03, 0.06], labels=["ITM 1-5%", "ATM +-1%", "OTM 1-3%", "OTM 3-6%"])
f["dteb"] = pd.cut(f.dte, [1, 7, 19, 45, 90], labels=["2-7", "8-19", "20-45", "46-90"])
f["premb"] = pd.cut(f.premium, [0, 1, 3, 10, 1000], labels=["<$1", "$1-3", "$3-10", ">$10"])

def model_full(prem):
    tick = 0.01 if prem < 3 else 0.05
    return 2 * max(tick, 0.02 * prem)

def agg(g):
    n = g.n.sum()
    if n < 200:
        return None
    mt, mx = g.sum_t.sum() / n, g.sum_x.sum() / n
    prem = float(np.median(g.premium))
    up = 2 * np.sqrt(max(-mt, 0)); pt = 2 * np.sqrt(max(-(mt + mx), 0))
    return pd.Series({"contract_days": len(g), "pairs": int(n), "median_premium": round(prem, 2),
                      "upper_$": round(up, 3), "point_$": round(pt, 3), "point_%prem": round(100 * pt / prem, 2),
                      "model_full_$": round(model_full(prem), 3), "model/point": round(model_full(prem) / pt, 1) if pt > 0 else np.nan})

def table(df, keys, title):
    rows = []
    for k, g in df.groupby(keys, observed=True):
        r = agg(g)
        if r is not None:
            rows.append(pd.concat([pd.Series(dict(zip(keys, k if isinstance(k, tuple) else (k,)))), r]))
    t = pd.DataFrame(rows)
    print(f"\n### {title}\n"); print(t.to_string(index=False))
    return t

pd.set_option("display.width", 200)
print("contract-sessions:", len(f), "sessions:", f.groupby(["sym", "day"]).ngroups)
table(f[f.dteb == "20-45"], ["sym", "period", "money"], "DTE 20-45 (the default plan) by underlying, period, moneyness")
table(f[f.money == "ATM +-1%"], ["sym", "dteb"], "At the money, by days to expiry (all years)")
table(f[(f.dteb == "20-45")], ["sym", "premb"], "DTE 20-45 by premium")
