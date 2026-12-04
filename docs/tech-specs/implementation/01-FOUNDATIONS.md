# 01 — Foundations

**Goal:** a test harness inside the repo, the new package skeleton, and shared types.
No behaviour change.

## 1. Package layout (create as files are reached)

```
app/
  market/            __init__.py timebase.py bars.py daily.py          (02)
  indicators/        __init__.py core.py rolling_daily.py              (03)
  strategies/signals/__init__.py base.py registry.py                   (04, 05)
  strategies/signals/ donchian.py ma_cross.py tsmom.py
                      kestner_volume_reversal.py oscillator_regime.py  (05)
  execution_sim/     __init__.py costs.py simulate.py bt_executor.py records.py  (04)
  validation/        __init__.py schemas.py store.py ledger.py profiles.py       (06)
                     stats.py benchmark.py montecarlo.py regime.py sizing.py
                     gates.py                                           (07)
                     windows.py runner.py wfa.py timescale.py trials.py
                     pipeline.py                                        (08)
                     tasks.py metrics_export.py                         (09)
  api/routes/validation.py                                              (09)
tests/
  conftest.py  helpers/synth.py  unit/  integration/  slow/
pytest.ini
```

`app/execution/` already exists (broker adapters); that is why the simulator package is
named `execution_sim`.

## 2. Tasks

**T-01.1 Test harness.** `pytest.ini` at repo root:

```ini
[pytest]
testpaths = tests
pythonpath = app ../shared
addopts = -q --tb=short
markers =
    integration: needs database or redis
    slow: statistical controls, > 60 s
```

`tests/conftest.py` skips `integration` unless `RUN_INTEGRATION=1`, and `slow` unless
`RUN_SLOW=1`.

**T-01.2 Synthetic data helpers** `tests/helpers/synth.py`:

```python
def bars_from_closes(closes, *, start="2020-01-01", freq="1D", spread=0.0,
                     volume=None) -> pd.DataFrame
# columns open, high, low, close, volume; DatetimeIndex named "timestamp"
# open[t] = closes[t-1] (open[0] = closes[0]); high = max(open, close) + spread
# low = min(open, close) - spread; volume default 1.0
def gbm_bars(n, *, seed, freq="1h", daily_vol=0.03, drift_daily=0.0, start_price=100.0)
# log returns ~ N(drift/bpd - sigma^2/2, sigma^2), sigma = daily_vol/sqrt(bpd);
# high/low = max/min(open, close) * (1 ± |N(0, sigma/2)|); volume ~ lognormal(0, 0.5)
def regime_bars(segments: list[tuple[int, float, float]], *, seed, freq="1D")
# [(n_days, drift_daily, vol_daily), ...] concatenated
```

All generators use `numpy.random.default_rng(seed)`.

**T-01.3 Shared dataclasses** `app/validation/schemas.py` (extended by later files):

```python
class GateStatus(str, Enum): PASS="PASS"; FAIL="FAIL"; NA="NA"
class Verdict(str, Enum): approved="approved"; needs_review="needs_review"; rejected="rejected"

@dataclass(frozen=True)
class GateRecord:
    gate: str; rule: str; hard: bool; name: str; status: GateStatus
    metric: str; actual: float | None; threshold: float | None
    detail: str; book_ref: str; na_reason: str | None = None
    # __post_init__: status == NA requires non-empty na_reason, else ValueError
```

Every dataclass serialises with `dataclasses.asdict` followed by
`backtesting.serialize.jsonable`; NaN and ±inf become `null`.

**T-01.4 Packaging.** Add `__init__.py` files. Add nothing to `requirements.txt` yet.
Make sure the Docker image's `PYTHONPATH` (`/CryptoTAEngine/app:/CryptoTAEngine`) needs
no change.

## 3. Out of scope
No edits to existing modules in this file.

## 4. Acceptance tests (`tests/unit/test_foundations.py`)

| ID | Test | Expected |
|---|---|---|
| AT-01.1 | `bars_from_closes([10,12,11])` | open `[10,10,12]`, high `[10,12,12]`, low `[10,10,11]` |
| AT-01.2 | `gbm_bars(100, seed=7)` twice | identical frames; all `low ≤ open,close ≤ high`; all prices > 0 |
| AT-01.3 | `GateRecord(status=NA, na_reason=None, …)` | `ValueError` |
| AT-01.4 | serialise a record with `actual=float("nan")` | JSON has `"actual": null` |

## 5. Regression suite (run after every file)

```bash
# repo tests
cd CryptoTAEngine && ../CryptoPythonenv/bin/python -m pytest
# parent workspace baseline (16 passed on 2026-12-04)
cd .. && CryptoPythonenv/bin/python -m pytest -p no:cacheprovider \
  tests/integration/test_backtest_golden.py tests/unit/test_coverage.py \
  tests/unit/test_strategy_registry.py tests/unit/test_intent_replay.py \
  tests/unit/test_signal_strategy.py -q
```

`test_strategy_registry.py` may assert the registry contents. File 05 adds strategies;
if that test then fails, report it and propose the edit; do not silently change tests
outside this repo.

**Done when:** AT-01.* pass and the baseline is still 16 passed.
