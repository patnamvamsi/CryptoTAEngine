# 19 — Paper bridge (v1.5)

Starts after M3 **and** at least one strategy+symbol has `verdict=approved`.
Paper only. Nothing here authorises live trading. Design record: `../04`.

**Correction to `../04`:** it says the Decision Engine runner is reused unchanged. As of
2026-12-04 `app/runner/service.py` reads closed **1m** bars, keeps at most 500, builds
only `RSIStrategy` and submits with `source="vritti.rsi"`. Runner changes are required
(T-19.3). (DEC-14)

## 1. Tasks

**T-19.1 Share the signal code.** Move `app/indicators`, `app/strategies/signals` and
`market/timebase.py` into `shared/shared/` (`shared.indicators_np`, `shared.signals`,
`shared.timebase`; do not clash with the existing `shared.indicators`). TA Engine
imports them from there; keep thin re-export modules. All earlier tests unchanged.

**T-19.2 Adapter** `shared/signals/bridge.py`:

```python
class ModelSignalStrategy:              # implements SignalStrategy
    name: str                           # "<strategy_id>"
    warmup: int                         # bars of the strategy timeframe
    def __init__(self, strategy_id, params, venue, timeframe)
    def on_bar(bar, state) -> SignalIntent | None
```
- `state.bars` holds bars of the **strategy timeframe**.
- On each call: `prepare` on all held bars, replay `decide` from the first bar with a
  Position derived from its own replay, compare the final target with
  `state.last_side`-implied position (`state.extras["side"]`).
- Emit BUY on 0→1, SELL on 1→0, else None. `source="vritti.<strategy_id>"`,
  deterministic `intent_id = sha1(source|symbol|bar.ts|side)`.
- Entry index/price come from `state.extras`, set by the runner from fills.
- Long-only: SELL with no position is dropped and logged.
- Never append to `state.bars`.

**T-19.3 Runner** (Decision Engine): aggregate closed 1m bars into the strategy
timeframe (UTC, left labelled, only complete buckets); retain
`warmup_bars + 500`; warm from history on arm without submitting; support a list of
armed `(strategy, symbol, timeframe, validation_id)` from config; use the strategy's
`source`; keep a cursor per timeframe.

**T-19.4 Arming rules.** Arm only when the referenced validation run is
`approved`, run_class not exploratory, same strategy/symbol/timeframe. Operator adds
the source to `RiskLimits.live_sources` and symbol to `allowed_symbols`. Mode `paper`
only; refuse `live` in code for these sources.

**T-19.5 Sizing.** Use the report's `sizing` block: quantity = `f*paper_equity/price`;
caps in `RiskLimits` clamp (log `risk.cap_applied`). No sizing logic in DE.

**T-19.6 Kill switch.** Read kill status every dispatch; unreadable → abort, never
retry through.

**T-19.7 Halt line (F-27).** Per armed strategy keep a paper equity curve; drawdown >
`kill_line` → engage kill (`actor="risk-monitor"`, structured reason), log
`f27.suspended`. Release is human.

**T-19.8 Slippage loop (F-19).** Store `intended_price` (signal bar close) with each
paper fill; weekly median `|fill-intended|/intended` per instrument; two consecutive
weeks above the profile floor → **propose** a profile change (a human promotes it).
Paper fills that use the model's own slippage are not a measurement: label them so.

## 2. Acceptance tests

| ID | Test | Expected |
|---|---|---|
| AT-19.1 | adapter fed bar by bar vs research run on same bars, each v1 strategy | identical signal timestamps |
| AT-19.2 | runner aggregation of 1m → 1h vs `load_bars` | equal frames |
| AT-19.3 | restart mid-position | same state, no duplicate intent |
| AT-19.4 | kill engaged / unreadable | no order; logged |
| AT-19.5 | sizing 10× cap | clamped, logged |
| AT-19.6 | SELL while flat | dropped, logged |
| AT-19.7 | drawdown beyond `kill_line`; release; breach again | engaged twice |
| AT-19.8 | arm with rejected or exploratory run; mode live | refused |
| AT-19.9 | existing DE and shared tests | unchanged |
| AT-19.10 (manual) | ≥ 2 weeks paper | fill comparison report |
