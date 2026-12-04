"""A short, cheap validation profile and run for tests."""
from validation.pipeline import new_run
from validation.profiles import BASELINE_ID, clone, ensure_baseline, get_profile, save

SHORT = {"wfa.is_years_min": 1, "dof.max_ratio": 0.4, "mc.n_iter": 1000,
         "timescale.frames": ["1d"], "timescale.min_positive": 1}


def short_profile(session, name="short", **changes):
    ensure_baseline(session)
    return save(session, clone(get_profile(session, BASELINE_ID), {**SHORT, **changes}, name, "test"))


def queued_run(session, profile, **over):
    args = dict(strategy="donchian_breakout", symbol="BTCUSDT", exchange="binance", timeframe="1d",
                start="2020-01-01", end="2023-03-31")
    args.update(over)
    return new_run(session, profile=profile, **args).id
