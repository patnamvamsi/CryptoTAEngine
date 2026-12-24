"""Do the estimators recover a known spread from simulated 1m trade bars?"""
import numpy as np
from est import delta, roll_terms, adjusted_range, hedged_pairs
rng = np.random.default_rng(7)

def session(spread, rate, beta=0.5, S0=500.0, vol_day=0.01, secs=390*60):
    dS = rng.normal(0, S0 * vol_day / np.sqrt(secs), secs)
    S = S0 + np.cumsum(dS)
    O = 10.0 + beta * (S - S0)                          # efficient option price
    n = rng.poisson(rate / 60.0, secs)                  # trades per second
    rows = {}
    for t in np.nonzero(n)[0]:
        for _ in range(n[t]):
            px = O[t] + rng.choice([-1, 1]) * spread / 2
            rows.setdefault(t // 60, []).append(px)
    mins = np.array(sorted(rows))
    o = np.array([rows[k][0] for k in mins]); c = np.array([rows[k][-1] for k in mins])
    h = np.array([max(rows[k]) for k in mins]); l = np.array([min(rows[k]) for k in mins])
    v = np.array([len(rows[k]) for k in mins], dtype=float)
    Sm = S.reshape(-1, 60)
    return mins, o, h, l, c, v, Sm[mins, -1], Sm[mins].max(1), Sm[mins].min(1)

if __name__ == "__main__":
  for spread in (0.01, 0.03, 0.10):
      for rate in (2, 10, 60):
          terms, ranges = [], []
          for _ in range(20):
              m, o, h, l, c, v, Sc, Sh, Sl = session(spread, rate)
              dO, dS, _ = hedged_pairs(m, c, Sc)
              b = delta(dO, dS)
              terms.append(roll_terms(m, c, Sc, b)); ranges.append(adjusted_range(h, l, Sh, Sl, v, b, 5))
          cov = np.mean(np.concatenate(terms)); r = np.concatenate(ranges)
          roll = 2 * np.sqrt(-cov) if cov < 0 else float("nan")
          print(f"true {spread:.2f} trades/min {rate:>3}: hedged Roll {roll:.4f}  adj range median {np.median(r) if len(r) else float('nan'):.4f}")
