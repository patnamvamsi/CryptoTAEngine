# 04 — CryptoDecisionEngine (contract + v1.5 bridge spec)

Scope: **no v1 code changes.** This document pins the contracts the new engine code
consumes, and specifies the v1.5 paper/live bridge end-to-end.

---

## 1. v1: what the TA Engine consumes (existing, unchanged)

| Contract | Location | Contract |
|---|---|---|
| Kill status read | `GET /oms/kill` (00 §6) | 200 with `oms_risk_state` shape; **503 `kill_unreadable` on unreadable state** |
| Kill write | `POST /oms/kill` | body `{engaged, reason, actor}` — WebServer-only path (02 §3.4) |
| Fail-closed behavior | `app/risk/gate.py::KillUnreadable` | any order submission while kill state unreadable → 503; dispatch code must treat 503 as *abort*, never *retry-through* |
| Risk limits | `shared/schemas.py::RiskLimits` | `max_notional_per_order`, `allowed_symbols`, `allow_live` (default False), `allow_short` (default False), `live_sources` allow-list — these are the hard execution ceilings; the TA Engine's sizing proposal (01 §4.7) must produce qty **within** these limits, not around them |
| Signal intake | `signal_intents` table + `runner_cursors` | intents are appended by the runner; the TA Engine is a **reader** only for replay/diagnostics in v1 |

**Rule (00 §6, restated):** backtests and validation never call the kill switch.
Only intent dispatch does.

## 2. v1.5 paper bridge — end-to-end spec

Trigger: a strategy row in `validation_runs` with `verdict = 'approved'`.

### 2.1 Shared strategy implementation (new file in `shared/`)

`shared/strategies/donchian.py` (first one; one per approved strategy):

```python
class DonchianBreakout:
    name = "donchian"
    def __init__(self):
        self.params = {}; self.warmup = 40
    def setup(self, params): ...          # defaults per 01 §3.1
    def on_bar(self, bar, state) -> Optional[SignalIntent]:
        # closes = [b.close for b in state.bars]  (bar is already last element)
        # entry: close > max(highs[-entry_len:])   (current bar excluded from window)
        # exit:  close < min(lows[-exit_len:])
        # returns SignalIntent(source="vritti.donchian", side=BUY/SELL,
        #                      as_of=bar.ts, features={...}, stop=None)
    def on_stop(self): ...
```

Constraints (enforced by existing adapters, 01 §3.1):
- `on_bar` must not append to `state.bars` (RuntimeError on violation — existing).
- `warmup` must equal the longest indicator window (entry_len) so no signal fires
  before the window is full.
- `source` id = `vritti.<name>` — this string is the allow-list key (2.3).
- Long-only v1.5: emit BUY intents only; SELL intents = close-position (runner maps
  SELL with open position → reduce-only order; SELL with flat position → dropped +
  logged). This matches `OrderIntent.reduce_only` and the adapter's existing
  `if not self.position: skip sell` behavior.

### 2.2 Sizing handoff

The runner (DE) does not know Kelly. The approved strategy's `SizingProposal` (01
§4.7) is the *only* sizing source:

- Paper mode: intent `features` carry `{"proposed_qty": …, "notional": …, "basis": …}`;
  the DE OMS applies `RiskLimits` caps (2.1) as the final authority — if
  `proposed_qty > cap`, the order is capped, not rejected (log the cap application).
- Live mode (beyond v1.5 scope, stated for completeness): same caps + exchange
  `stepSize`/lot rounding in the adapter (existing `binance_filters.py` pattern).

### 2.3 Allow-list & enable sequence (process, logged in 00 §9)

1. `verdict = 'approved'` for the strategy+symbol (DB fact).
2. Operator adds `vritti.<name>` to `RiskLimits.live_sources` (DE config) **and** the
   symbol to `allowed_symbols` — both changes are one PR + one 00 §9 change-log row.
3. `ExecutionMode.paper` runs first for ≥ 2 weeks; paper fills are compared against
   the backtest's expected fill model (01 §7) — divergence > 2× slippage floor on the
   median triggers a review, not a silent accept (F-19 feedback loop, 00 §5).
4. Live enablement is a **separate go/no-go** (proposal Phase 4) — nothing in this
   spec authorizes it.

### 2.4 Kill interaction at dispatch

```
dispatch(strategy, bar):
    state = kill_status(venue)          # 01 §10; 503 → abort + log {"event":"dispatch.aborted","reason":"kill_unreadable"}
    if state.kill_engaged and venue in state.kill_venues: abort + log
    else: submit intent
```

No caching of kill state longer than one dispatch cycle (state is cheap to read;
staleness is not).

## 3. What DE never changes in this program

- OMS core, paper accounting, adapters, runner clock/cursor logic.
- `RiskLimits` defaults (the binance 200 USDT order cap stays — it is the safety net
  above every sizing proposal).
- Alerting (Alertmanager `receiver: none` in the monitoring stack stays; kill engage
  is a UI action, not an alert).

## 4. Acceptance (v1.5)

1. `shared/strategies/donchian.py` passes the TA Engine golden tests (01 §14.1) via
   `BacktraderStrategyAdapter` — identical signal sequence to the backtrader
   implementation (cross-implementation parity is the whole point of the shared
   protocol).
2. With kill engaged, dispatch is blocked and logged; with kill released, the intent
   appears in `signal_intents` (paper).
3. Capping: a sizing proposal 10× the `max_notional_per_order` cap produces a
   cap-clamped paper order, log line present, no exception.
4. SELL-with-flat-position intents are dropped + logged (long-only guard).
