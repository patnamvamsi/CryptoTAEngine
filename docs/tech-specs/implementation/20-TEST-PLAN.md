# 20 — Test plan and acceptance criteria

The detailed cases are the `AT-` tables in each file. This file says how they are
organised, what must be true to release, and where each catalogue entry is covered.

## 1. Levels

| Level | Location | Runs | Needs | Budget |
|---|---|---|---|---|
| Unit | `tests/unit/` | every task | nothing external | < 3 min total |
| Parity and causality | `tests/unit/` | every task | nothing | included |
| API / task | `tests/unit/test_api_*.py` | from 09 | SQLite, fake provider | included |
| Integration | `tests/integration/` (`RUN_INTEGRATION=1`) | end of a file that touches data | TimescaleDB, Redis | < 30 min |
| Slow statistical | `tests/slow/` (`RUN_SLOW=1`) | before each milestone | nothing | hours allowed |
| Regression | parent `../tests` (01 §5) | end of every file | parent env | < 5 min |
| UI | Django tests + manual checklist | 10 | WebServer | — |

## 2. Test principles

1. Expected values are **independent** of the code under test: hand-computed, from
   this spec, or from a separate direct loop inside the test.
2. Randomness is seeded. Tolerance: `1e-9` for pure arithmetic, stated otherwise.
3. Every strategy has: fixture, causality, parity (market-order strategies), invalid
   parameters, registry exposure.
4. Every gate has: pass, fail, boundary, NA.
5. A bug fix starts with a failing test.
6. No test may depend on live market data values; integration tests assert structure,
   coverage and invariants, not performance.
7. No test asserts that a strategy is profitable on real data.

## 3. Cross-cutting invariants (`tests/unit/test_invariants.py`, grows with the code)

| ID | Invariant | From |
|---|---|---|
| INV-1 | no look-ahead: truncating or altering future bars never changes past decisions, trades or indicators | 03 |
| INV-2 | every fill is at a bar open (or a defined order price) of a bar after the decision | 04 |
| INV-3 | `final - initial = Σ net trade pnl` when flat at the end | 04 |
| INV-4 | costs never increase net result: doubling costs cannot raise final equity for a fixed signal list | 04 |
| INV-5 | gross exposure never exceeds 1.0 | 04, 13 |
| INV-6 | determinism: same inputs, same report (except ids and timestamps) | 08 |
| INV-7 | ledger rows only increase; N used by DSR ≥ distinct trials of this run | 06, 08 |
| INV-8 | OOS data never influences the choice of its own parameters | 08 |
| INV-9 | verdict is a pure function of the gate records and run class | 07 |
| INV-10 | a failed or partial run can never be `approved` | 08, 09 |
| INV-11 | legacy backtest results unchanged | 01 |

## 4. Milestone release criteria

**M1 (files 01–05)** — AT-01…05 pass; INV-1–5, 11 pass; manual backtest of each v1
strategy on BTCUSDT 1d 2019–2025 completes, trade list spot-checked against the chart
for five trades per strategy (record the check).

**M2 (06–08)** — AT-06…08 pass; INV-6–10; AT-08.16 negative control passes
(≤ 5/100 approved); one real full run completes within the runtime ceiling.

**M3 (09)** — 09 §5 checklist. **M4 (10)** — AT-10.1–10.10.

**Waves** — all earlier tests still pass; new strategies meet 11 §0; pre-registration
notes exist and predate the first validation run (compare git dates).

**v1.5 (19)** — AT-19.1–19.10.

## 5. Performance criteria

| ID | Criterion |
|---|---|
| PERF-1 | one backtrader run, 8 years of 1h bars (~73k): < 60 s |
| PERF-2 | `block_bootstrap`, 10,000 iterations × 3,000 days: < 30 s, < 200 MB |
| PERF-3 | full validation of `donchian_breakout` BTCUSDT 1d: < 20 min |
| PERF-4 | full 1h validation: within `wfa.runtime_ceiling_s` or rejected at preflight with the estimate |

If PERF-1 or PERF-4 cannot be met, report measurements and propose a fix (for example
the reference simulator for in-sample search, after parity). Do not shrink grids,
windows or iterations.

## 6. Outcomes that are not test failures

A strategy being `rejected`; `oscillator_regime` failing `regime`; `luxor` failing
`costs`; rare-signal strategies failing trade floors. Report them. Changing a threshold,
grid or window **after** seeing a result requires a new exploratory profile and the
owner's decision, and it adds trials.

## 7. Report required at the end of every file

```
File: IMP-NN        Commit: <sha or "uncommitted">
Tests: <passed>/<total>; skipped: <ids and why>
Regression: <repo> / <parent baseline>
Deviations from spec: <none | list with reason>
Open questions: <none | list>
```

## 8. Traceability — all 86 catalogue entries

| Spec file | Count | IDs |
|---|---|---|
| 05 v1 | 5 | TR-01, TR-05, TR-07, MR-01, MR-02 |
| 11 wave 2 | 4 | TR-04, TR-09, TR-10, MR-10 |
| 12 wave 3 | 6 | TR-02, TR-11, TR-15, TR-18, TR-22, MR-06 |
| 14 wave 4 | 7 | TR-17, TR-19, TR-20, TR-21, TR-27, MR-20, IM-05 |
| 15 wave 5 | 3 | SA-01, SA-03, SA-04 |
| 16 backlog | 28 | TR-03, TR-06, TR-08, TR-12, TR-13, TR-14, TR-16, TR-23, TR-24, TR-25, MR-03, MR-04, MR-05, MR-08, MR-09, MR-11, MR-12, MR-13, MR-14, MR-15, MR-16, SA-05, SA-06, SA-07, SE-01, SE-02, SE-04, SE-05 |
| 17 data-gated | 20 | TR-30, MR-17, MR-18, SA-02, IM-01, IM-02, IM-03, SE-06, SE-07, SE-08, MT-01, MT-02, MT-03, EV-01, OP-01, OP-02, OP-03, OP-04, OP-05, OP-06 |
| 18 blocked | 11 | TR-26, TR-28, TR-29, MR-07, MR-19, IM-04, IM-06, IM-07, IM-08, SE-03, EV-02 |
| 18 excluded | 2 | MM-01, MM-02 |

Components (catalogue §8–9): EX, FL, OV, PF, PS → 13 §8–9.

What "specified" means differs by row: 05–15 can be built as written (IM-05 harness
only); 16 as written once adaptations are signed off; 17 only after its data exists, and
some rows still name a rule to extract; OP rows are intent only; 18 is not buildable.
