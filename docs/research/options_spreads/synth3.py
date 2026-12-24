import numpy as np
from est import delta, roll_terms, hedged_pairs, gap_to_minute_end
from synth import session
rng = np.random.default_rng(5)
print("true | upper bound (uncorrected) | point (theory slope -1)   [mixed rates 1-60/min, vol 0.5-2%/day, delta 0.2-0.8]")
for spread in (0.01, 0.03, 0.05, 0.10, 0.20, 0.40):
    terms, xs = [], []
    for _ in range(60):
        rate = float(rng.choice([1, 2, 5, 10, 30, 60])); vol = float(rng.choice([0.005, 0.01, 0.02])); beta = float(rng.choice([0.2, 0.5, 0.8]))
        m, o, h, l, c, v, Sc, Sh, Sl = session(spread, rate, beta=beta, vol_day=vol)
        dO, dS, _ = hedged_pairs(m, c, Sc); b = delta(dO, dS)
        t = roll_terms(m, c, Sc, b)
        if not len(t): continue
        s2 = np.var(np.diff(Sc)[np.diff(m) == 1])
        terms.append(t); xs.append(np.full(len(t), b * b * s2 * gap_to_minute_end(len(m) / 390)))
    t = np.concatenate(terms); x = np.concatenate(xs)
    up = 2 * np.sqrt(max(-t.mean(), 0)); pt = 2 * np.sqrt(max(-(t + x).mean(), 0))
    print(f"{spread:.2f} | {up:.3f} | {pt:.3f}")
